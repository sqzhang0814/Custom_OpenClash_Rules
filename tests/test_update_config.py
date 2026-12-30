import hashlib
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update_config as config


class FetchAuthenticationTests(unittest.TestCase):
    def test_token_is_limited_to_upstream_api_request(self):
        with patch.dict("os.environ", {"GITHUB_TOKEN": "test-token"}), patch.object(
            config, "urlopen"
        ) as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b"ok"
            config.fetch_text(config.UPSTREAM_COMMIT_URL)
            api_request = urlopen.call_args.args[0]
            self.assertEqual(api_request.get_header("Authorization"), "Bearer test-token")
            self.assertNotIn("Authorization", api_request.headers)
            config.fetch_text(config.raw_url("abc", "example.yaml"))
            self.assertIsNone(urlopen.call_args.args[0].get_header("Authorization"))

    def test_api_request_works_without_token(self):
        with patch.dict("os.environ", {}, clear=True), patch.object(config, "urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b"ok"
            config.fetch_text(config.UPSTREAM_COMMIT_URL)
            self.assertIsNone(urlopen.call_args.args[0].get_header("Authorization"))


class BusinessProviderTests(unittest.TestCase):
    group = (
        '  - name: "Example"\n'
        "    type: select\n"
        "    proxies:\n"
        '      - "🎯 全球直连"\n'
        '      - "Region"\n'
    )
    prefix = (
        "proxy-providers:\n"
        "  provider1:\n"
        "    type: http\n"
        "    health-check:\n"
        "      enable: true\n"
        "      url: https://www.gstatic.com/generate_204\n"
        "      interval: 300\n"
        "proxy-groups:\n"
    )
    suffix = 'rules:\n  - "MATCH,Example"\n'

    def setUp(self):
        self.microsoft_group = patch.object(
            config,
            "MICROSOFT_CN_SOURCE_GROUP",
            "Example",
        )
        self.microsoft_cn_group = patch.object(
            config,
            "MICROSOFT_CN_GROUP",
            "Example CN",
        )
        self.microsoft_group.start()
        self.microsoft_cn_group.start()
        self.addCleanup(self.microsoft_group.stop)
        self.addCleanup(self.microsoft_cn_group.stop)
        self.business = patch.object(config, "BUSINESS_SELECT_GROUPS", ("Example",))
        self.regions = patch.object(config, "REGION_GROUPS", ())
        self.business.start()
        self.regions.start()
        self.addCleanup(self.business.stop)
        self.addCleanup(self.regions.stop)

    def source(self, use=""):
        suffix = (
            'rules:\n'
            '  - "GEOSITE,onedrive,💾 OneDrive"\n'
            '  - "GEOSITE,bing,🤖 Copilot"\n'
            '  - "GEOSITE,google-gemini,🤖 Gemini"\n'
            '  - "GEOSITE,category-ai-!cn,🤖 国外AI服务"\n'
            '  - "GEOSITE,microsoft,Example"\n'
            '  - "GEOSITE,google,🇬 谷歌服务"\n'
            '  - "MATCH,Example"\n'
            'rule-providers:\n'
            "  Existing:\n"
            "    type: http\n"
        )
        return self.prefix + self.group + use + suffix

    def test_missing_use_is_repaired_in_rendering_not_required_upstream(self):
        source = self.source()
        config.validate_upstream_yaml(source)
        with self.assertRaises(ValueError):
            config.validate_rendered_yaml(source)
        rendered = config.render_yaml(source, ["DOMAIN,example.org,DIRECT"], "fixture")
        block = config.group_block(rendered, "Example")
        self.assertEqual(
            config.proxy_lines(block, "Example"),
            [
                '      - "🎯 全球直连"\n',
                '      - "Novix"\n',
                '      - "Region"\n',
            ],
        )
        self.assertIn('  - name: "Novix"\n', rendered)
        self.assertEqual(config.provider_health_check_interval(rendered), 180)
        self.assertIn("    interval: 180\n", config.group_block(rendered, "Novix"))
        self.assertIn('rules:\n  # Personal rules', rendered)
        self.assertLess(rendered.index("DOMAIN,example.org,DIRECT"), rendered.index("MATCH,Example"))
        config.validate_rendered_yaml(rendered)
        self.assertEqual(config.ensure_business_provider_nodes(rendered), rendered)

    def test_append_preserves_other_provider_comments_and_order(self):
        use = '    use: # subscriptions\n      # keep this\n      - "other-provider" # original\n'
        source = self.source(use)
        rendered = config.ensure_business_provider_nodes(source)
        self.assertEqual(rendered, self.source(use + "      - provider1\n"))
        self.assertEqual(config.ensure_business_provider_nodes(rendered), rendered)
        config.validate_upstream_yaml(rendered)
        providers = config.business_use_list(
            config.group_block(rendered, "Example"), "Example"
        )[1]
        self.assertEqual(providers, ["other-provider", "provider1"])

    def test_existing_provider_is_unchanged_including_quotes(self):
        for item in ("provider1", '"provider1"', "'provider1'"):
            with self.subTest(item=item):
                source = self.source(f"    use:\n      - other\n      - {item} # existing\n")
                self.assertEqual(config.ensure_business_provider_nodes(source), source)
                config.validate_upstream_yaml(source)
                providers = config.business_use_list(
                    config.group_block(source, "Example"), "Example"
                )[1]
                self.assertEqual(providers, ["other", "provider1"])

    def test_ambiguous_or_unsupported_use_fails_closed(self):
        for use in (
            "    use: [other]\n",
            "    use:\n",
            "    use:\n      - provider1\n      - provider1\n",
            "    use:\n      - other\n    use:\n      - provider1\n",
            '    "use":\n      - other\n',
            "    use:\n      - {name: other}\n",
        ):
            with self.subTest(use=use), self.assertRaises(ValueError):
                config.ensure_business_provider_nodes(self.source(use))

    def test_nonselect_missing_and_duplicate_groups_are_rejected(self):
        for source in (
            self.source().replace("type: select", "type: fallback"),
            self.prefix + self.suffix,
            self.prefix + self.group * 2 + self.suffix,
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                config.validate_upstream_yaml(source)

    def test_region_contract_is_still_strict(self):
        with patch.object(config, "REGION_GROUPS", ("Example",)):
            with self.assertRaises(ValueError):
                config.validate_upstream_yaml(self.source("    use:\n      - provider1\n"))

    def test_last_group_stops_at_next_section(self):
        suffix = self.suffix + "    use: [unrelated-rule-field]\n"
        source = self.prefix + self.group + suffix
        self.assertEqual(config.group_block(source, "Example"), self.group)
        rendered = config.ensure_business_provider_nodes(source)
        self.assertTrue(rendered.endswith(suffix))

    def test_novix_is_inserted_into_select_groups_outside_business_list(self):
        extra_group = (
            '  - name: "Telegram Extra"\n'
            "    type: select\n"
            "    proxies:\n"
            '      - "♻️ 自动选择"\n'
        )
        source = (
            self.prefix
            + self.group
            + extra_group
            + "rule-providers:\n"
            "  Existing:\n"
            "    type: http\n"
            "rules:\n"
            '  - "MATCH,Example"\n'
        )
        rendered = config.inject_novix_group(source)
        rendered = config.inject_novix_candidates(rendered)
        config.assert_novix_second(rendered, "Telegram Extra")


class MicrosoftGeminiAndPersonalTests(unittest.TestCase):
    def setUp(self):
        business = patch.object(
            config,
            "BUSINESS_SELECT_GROUPS",
            ("Ⓜ️ 微软服务", "💾 OneDrive", "🤖 Gemini"),
        )
        regions = patch.object(config, "REGION_GROUPS", ())
        business.start()
        regions.start()
        self.addCleanup(business.stop)
        self.addCleanup(regions.stop)

    def source(self):
        candidates = (
            "🎯 全球直连",
            "🚀 手动选择",
            "♻️ 自动选择",
        )
        group_lines = lambda name: (
            f'  - name: "{name}"\n'
            "    type: select\n"
            "    proxies:\n"
            + "".join(f'      - "{candidate}"\n' for candidate in candidates)
        )
        return (
            "proxy-providers:\n"
            "  provider1:\n"
            "    type: http\n"
            "    health-check:\n"
            "      enable: true\n"
            "      url: https://www.gstatic.com/generate_204\n"
            "      interval: 300\n"
            "proxy-groups:\n"
            + group_lines("Ⓜ️ 微软服务")
            + group_lines("💾 OneDrive")
            + group_lines("🤖 Gemini")
            + "\nrule-providers:\n"
            "  Existing:\n"
            "    type: http\n"
            "rules:\n"
            '  - "GEOSITE,onedrive,💾 OneDrive"\n'
            '  - "GEOSITE,bing,🤖 Copilot"\n'
            '  - "GEOSITE,google-gemini,🤖 Gemini"\n'
            '  - "GEOSITE,category-ai-!cn,🤖 国外AI服务"\n'
            '  - "GEOSITE,microsoft,Ⓜ️ 微软服务"\n'
            '  - "GEOSITE,google,🇬 谷歌服务"\n'
            '  - "MATCH,🐟 漏网之鱼"\n'
        )

    def test_microsoft_cn_group_provider_and_rule_order(self):
        rendered = config.render_yaml(self.source(), [], "fixture")
        cn_block = config.group_block(rendered, "Ⓜ️ 微软服务CN")
        self.assertIn("    use:\n      - provider1\n", cn_block)
        self.assertEqual(
            config.proxy_lines(cn_block, "Ⓜ️ 微软服务CN"),
            [
                '      - "🎯 全球直连"\n',
                '      - "Novix"\n',
                '      - "🚀 手动选择"\n',
                '      - "♻️ 自动选择"\n',
            ],
        )
        self.assertIn('  - name: "Novix"\n', rendered)
        self.assertIn("    type: fallback\n", config.group_block(rendered, "Novix"))
        self.assertIn(
            f"    filter: '{config.NOVIX_FILTER}'\n",
            config.group_block(rendered, "Novix"),
        )
        novix_block = config.group_block(rendered, "Novix")
        self.assertLess(
            novix_block.index("HY2|Hysteria2"),
            novix_block.index("REALITY"),
        )
        self.assertIn("    interval: 180\n", config.group_block(rendered, "Novix"))
        self.assertLess(rendered.index("GEOSITE,onedrive"), rendered.index("GEOSITE,bing"))
        self.assertLess(rendered.index("GEOSITE,bing"), rendered.index("RULE-SET,Microsoft_CN"))
        self.assertLess(
            rendered.index("RULE-SET,Microsoft_CN"),
            rendered.index("GEOSITE,microsoft,Ⓜ️ 微软服务"),
        )
        self.assertIn(config.MICROSOFT_CN_PROVIDER_URL, rendered)
        config.validate_rendered_yaml(rendered)

    def test_upstream_gemini_group_and_rule_precede_ai_and_google(self):
        for category in ("google-gemini", "google-deepmind"):
            with self.subTest(category=category):
                source = self.source().replace(
                    '  - "GEOSITE,google-gemini,🤖 Gemini"\n',
                    f'  - "GEOSITE,{category},🤖 Gemini"\n',
                )
                rendered = config.render_yaml(source, [], "fixture")
                gemini_block = config.group_block(rendered, "🤖 Gemini")
                self.assertIn("    type: select\n", gemini_block)
                self.assertIn("    use:\n      - provider1\n", gemini_block)
                self.assertLess(
                    rendered.index(f'  - "GEOSITE,{category},🤖 Gemini"\n'),
                    rendered.index('  - "GEOSITE,category-ai-!cn,🤖 国外AI服务"\n'),
                )
                self.assertLess(
                    rendered.index(f'  - "GEOSITE,{category},🤖 Gemini"\n'),
                    rendered.index('  - "GEOSITE,google,🇬 谷歌服务"\n'),
                )
                config.validate_rendered_yaml(rendered)

    def test_duplicate_gemini_rules_are_rejected(self):
        source = self.source().replace(
            '  - "GEOSITE,google-gemini,🤖 Gemini"\n',
            '  - "GEOSITE,google-gemini,🤖 Gemini"\n'
            '  - "GEOSITE,google-deepmind,🤖 Gemini"\n',
        )
        with self.assertRaises(ValueError):
            config.render_yaml(source, [], "fixture")

    def test_personal_conf_uses_personal_filename(self):
        upstream_conf = (
            "[General]\n"
            "DOWNLOAD_FILE = url=https://example.invalid/original.yaml, path=/etc/openclash/config/Custom_Clash_Full.yaml\n"
            "CONFIG_FILE = /etc/openclash/config/Custom_Clash_Full.yaml\n"
            "SUB_INFO_URL = $EN_KEY1\n"
            "RESTART = true\n"
            "[Overwrite]\n"
            "ruby_map_edit \"$CONFIG_FILE\" x y z \"$EN_KEY1\"\n"
        )
        digest = hashlib.sha256(b"personal-yaml-fixture\n").hexdigest()
        rendered = config.render_conf(
            upstream_conf,
            "fixture",
            config.PERSONAL_YAML_FILENAME,
            linked_yaml_sha256=digest,
        )
        config.validate_rendered_personal_conf(rendered, digest)
        self.assertNotIn("Custom_Clash_Full_Apple", rendered)
        self.assertIn(", force=false, cron=55 5 * * *, restart=false\n", rendered)
        self.assertIn("\nRESTART = true\n", rendered)
        self.assertIn(f"{config.PERSONAL_YAML_DIGEST_PREFIX}{digest}\n", rendered)

    def test_personal_update_policy_overrides_upstream_without_changing_original(self):
        source = (
            "[General]\n"
            "DOWNLOAD_FILE = url=https://example.invalid/a, path=/etc/openclash/config/Custom_Clash_Full.yaml, force=true, cron=0 3 * * 1, ua=ExistingAgent, restart=false\n"
            "CONFIG_FILE = /etc/openclash/config/Custom_Clash_Full.yaml\n"
            "SUB_INFO_URL = $EN_KEY1\n"
            "RESTART = true\n"
            "[Overwrite]\n"
            'ruby_map_edit "$CONFIG_FILE" x y z "$EN_KEY1"\n'
        )
        digest = hashlib.sha256(b"personal-yaml-fixture\n").hexdigest()
        personal = config.render_conf(
            source,
            "fixture",
            config.PERSONAL_YAML_FILENAME,
            linked_yaml_sha256=digest,
        )
        config.validate_rendered_personal_conf(personal, digest)
        download = next(line for line in personal.splitlines() if line.startswith("DOWNLOAD_FILE"))
        for key in ("force=", "cron=", "restart="):
            self.assertEqual(download.count(key), 1)
        self.assertIn("ua=ExistingAgent", download)
        self.assertTrue(download.endswith(", force=false, cron=55 5 * * *, restart=false"))
        self.assertIn("\nRESTART = true\n", personal)
        ordinary = config.render_conf(source, "fixture")
        self.assertIn("force=true, cron=0 3 * * 1, ua=ExistingAgent, restart=false", ordinary)
        self.assertNotIn(config.PERSONAL_YAML_DIGEST_PREFIX, ordinary)

    def test_personal_validator_rejects_lost_cache_or_daily_update_settings(self):
        source = (
            "[General]\n"
            "DOWNLOAD_FILE = url=https://example.invalid/a, path=/etc/openclash/config/Custom_Clash_Full.yaml\n"
            "CONFIG_FILE = /etc/openclash/config/Custom_Clash_Full.yaml\n"
            "SUB_INFO_URL = $EN_KEY1\n"
            "RESTART = true\n"
            "[Overwrite]\n"
            'ruby_map_edit "$CONFIG_FILE" x y z "$EN_KEY1"\n'
        )
        digest = hashlib.sha256(b"personal-yaml-fixture\n").hexdigest()
        good = config.render_conf(
            source,
            "fixture",
            config.PERSONAL_YAML_FILENAME,
            linked_yaml_sha256=digest,
        )
        for old, new in (
            ("force=false", "force=true"),
            ("cron=55 5 * * *", "cron=0 6 * * *"),
            ("restart=false", "restart=true"),
        ):
            with self.subTest(setting=old), self.assertRaises(ValueError):
                config.validate_rendered_personal_conf(good.replace(old, new))

    def test_personal_digest_links_yaml_bytes_but_not_original_conf(self):
        source = (
            "[General]\n"
            "DOWNLOAD_FILE = url=https://example.invalid/a, path=/etc/openclash/config/Custom_Clash_Full.yaml\n"
            "CONFIG_FILE = /etc/openclash/config/Custom_Clash_Full.yaml\n"
            "SUB_INFO_URL = $EN_KEY1\n"
            "RESTART = true\n"
            "[Overwrite]\n"
            'ruby_map_edit "$CONFIG_FILE" x y z "$EN_KEY1"\n'
        )
        first_yaml = b"proxies: []\n# content A\n"
        second_yaml = b"proxies: []\n# content B\n"
        first_digest = hashlib.sha256(first_yaml).hexdigest()
        second_digest = hashlib.sha256(second_yaml).hexdigest()
        first = config.render_conf(
            source, "fixture", config.PERSONAL_YAML_FILENAME, linked_yaml_sha256=first_digest
        )
        second = config.render_conf(
            source, "fixture", config.PERSONAL_YAML_FILENAME, linked_yaml_sha256=second_digest
        )
        self.assertNotEqual(first_digest, second_digest)
        self.assertNotEqual(first, second)
        self.assertIn(second_digest, second)
        self.assertNotIn(first_digest, second)
        config.validate_rendered_personal_conf(second, second_digest)
        with self.assertRaises(ValueError):
            config.validate_rendered_personal_conf(second, first_digest)
        self.assertNotIn(config.PERSONAL_YAML_DIGEST_PREFIX, config.render_conf(source, "fixture"))

    def test_personal_requires_valid_linked_digest(self):
        source = (
            "[General]\n"
            "DOWNLOAD_FILE = url=https://example.invalid/a, path=/etc/openclash/config/Custom_Clash_Full.yaml\n"
            "CONFIG_FILE = /etc/openclash/config/Custom_Clash_Full.yaml\n"
            "SUB_INFO_URL = $EN_KEY1\n"
            "RESTART = true\n"
            "[Overwrite]\n"
            'ruby_map_edit "$CONFIG_FILE" x y z "$EN_KEY1"\n'
        )
        for digest in (None, "", "0" * 63, "A" * 64, "g" * 64):
            with self.subTest(digest=digest), self.assertRaises(ValueError):
                config.render_conf(
                    source, "fixture", config.PERSONAL_YAML_FILENAME, linked_yaml_sha256=digest
                )
        digest = hashlib.sha256(b"personal-yaml-fixture\n").hexdigest()
        good = config.render_conf(
            source, "fixture", config.PERSONAL_YAML_FILENAME, linked_yaml_sha256=digest
        )
        marker = f"{config.PERSONAL_YAML_DIGEST_PREFIX}{digest}\n"
        for broken in (good.replace(marker, ""), good.replace(digest, "f" * 64), good + marker):
            with self.subTest(broken=broken[-90:]), self.assertRaises(ValueError):
                config.validate_rendered_personal_conf(broken, digest)


class NovixAndAppleCnTests(unittest.TestCase):
    def setUp(self):
        business = patch.object(
            config,
            "BUSINESS_SELECT_GROUPS",
            ("🍎 苹果服务", "Ⓜ️ 微软服务"),
        )
        regions = patch.object(config, "REGION_GROUPS", ())
        business.start()
        regions.start()
        self.addCleanup(business.stop)
        self.addCleanup(regions.stop)

    def source(self):
        candidates = (
            "🎯 全球直连",
            "🚀 手动选择",
            "♻️ 自动选择",
        )
        group_lines = lambda name: (
            f'  - name: "{name}"\n'
            "    type: select\n"
            "    proxies:\n"
            + "".join(f'      - "{candidate}"\n' for candidate in candidates)
        )
        return (
            "proxy-providers:\n"
            "  provider1:\n"
            "    type: http\n"
            "    health-check:\n"
            "      enable: true\n"
            "      url: https://www.gstatic.com/generate_204\n"
            "      interval: 300\n"
            "proxy-groups:\n"
            + group_lines("🍎 苹果服务")
            + group_lines("Ⓜ️ 微软服务")
            + "\nrule-providers:\n"
            "  Existing:\n"
            "    type: http\n"
            "rules:\n"
            '  - "GEOSITE,onedrive,💾 OneDrive"\n'
            '  - "GEOSITE,bing,🤖 Copilot"\n'
            '  - "GEOSITE,apple-tvplus,🎥 AppleTV+"\n'
            '  - "GEOSITE,apple,🍎 苹果服务"\n'
            '  - "GEOSITE,google-gemini,🤖 Gemini"\n'
            '  - "GEOSITE,category-ai-!cn,🤖 国外AI服务"\n'
            '  - "GEOSITE,microsoft,Ⓜ️ 微软服务"\n'
            '  - "GEOSITE,google,🇬 谷歌服务"\n'
            '  - "MATCH,🐟 漏网之鱼"\n'
        )

    def test_apple_cn_matches_microsoft_cn_and_novix_is_second(self):
        rendered = config.render_apple_yaml(self.source(), [], "fixture")
        apple_service = config.proxy_lines(
            config.group_block(rendered, "🍎 苹果服务"),
            "🍎 苹果服务",
        )
        apple_system = config.proxy_lines(
            config.group_block(rendered, "🍎 苹果系统服务"),
            "🍎 苹果系统服务",
        )
        apple_cn = config.proxy_lines(
            config.group_block(rendered, "🍎 苹果服务CN"),
            "🍎 苹果服务CN",
        )
        microsoft_cn = config.proxy_lines(
            config.group_block(rendered, "Ⓜ️ 微软服务CN"),
            "Ⓜ️ 微软服务CN",
        )
        expected_prefix = [
            '      - "🎯 全球直连"\n',
            '      - "Novix"\n',
        ]
        self.assertEqual(apple_service[:2], expected_prefix)
        self.assertEqual(apple_system[:2], expected_prefix)
        self.assertEqual(apple_cn[:2], expected_prefix)
        self.assertEqual(apple_cn, microsoft_cn)
        self.assertIn(
            "    use:\n      - provider1\n",
            config.group_block(rendered, "🍎 苹果服务CN"),
        )
        config.validate_rendered_apple_yaml(rendered, [])


if __name__ == "__main__":
    unittest.main()
