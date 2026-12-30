#!/usr/bin/env python3
"""Fail if the temporary cookie advisory exception expands beyond webdriver."""

from __future__ import annotations

from pathlib import Path
import json
import subprocess
import tomllib
import unittest


FIXED_VERSION = (0, 18, 3)
EXPECTED_VULNERABLE_VERSION = "0.16.2"
EXPECTED_PARENTS = {("webdriver", "0.53.0")}


def is_vulnerable_cookie(version: str) -> bool:
    core_and_build = version.split("+", 1)[0]
    release, prerelease_separator, _ = core_and_build.partition("-")
    parts = release.split(".")
    if len(parts) < 3 or not all(part.isdigit() for part in parts[:3]):
        raise ValueError(f"unsupported cookie version: {version}")
    release_version = tuple(int(part) for part in parts[:3])
    return bool(prerelease_separator) or release_version < FIXED_VERSION


def depends_on_exact_cookie(package: dict, version: str) -> bool:
    target = f"cookie {version}"
    return any(
        dependency == target or dependency.startswith(f"{target} ")
        for dependency in package.get("dependencies", [])
    )


def validate_lock_scope(packages: list[dict]) -> None:
    vulnerable_versions = {
        package["version"]
        for package in packages
        if package["name"] == "cookie" and is_vulnerable_cookie(package["version"])
    }
    expected_versions = {EXPECTED_VULNERABLE_VERSION}
    if vulnerable_versions != expected_versions:
        raise SystemExit(
            "unexpected vulnerable cookie versions: "
            f"expected {sorted(expected_versions)}, got {sorted(vulnerable_versions)}"
        )

    parents = {
        (package["name"], package["version"])
        for package in packages
        if depends_on_exact_cookie(package, EXPECTED_VULNERABLE_VERSION)
    }
    if parents != EXPECTED_PARENTS:
        raise SystemExit(
            "unexpected parents of cookie 0.16.2: "
            f"expected {sorted(EXPECTED_PARENTS)}, got {sorted(parents)}"
        )


def validate_features(features: list[str] | None) -> None:
    if features is None:
        raise SystemExit("cookie 0.16.2 is missing from cargo metadata resolve graph")
    if features:
        raise SystemExit(
            "cookie 0.16.2 enabled unexpected features: "
            f"{sorted(features)}; PrivateJar requires the private feature"
        )


def select_resolved_cookie_features(metadata: dict) -> list[str]:
    packages = {package["id"]: package for package in metadata["packages"]}
    matching_nodes = [
        node
        for node in metadata["resolve"]["nodes"]
        if (
            packages[node["id"]]["name"] == "cookie"
            and packages[node["id"]]["version"] == EXPECTED_VULNERABLE_VERSION
        )
    ]
    if len(matching_nodes) != 1:
        raise SystemExit(
            "expected exactly one cookie 0.16.2 resolve node, "
            f"found {len(matching_nodes)}"
        )

    node = matching_nodes[0]
    if "features" not in node:
        raise SystemExit("cookie 0.16.2 resolve node is missing the features key")
    features = node["features"]
    if features is None:
        raise SystemExit("cookie 0.16.2 resolve node has null features")
    if not isinstance(features, list):
        raise SystemExit("cookie 0.16.2 resolve node features must be a list")
    if features:
        raise SystemExit(
            "cookie 0.16.2 enabled unexpected features: "
            f"{sorted(features)}; PrivateJar requires the private feature"
        )
    return features


def load_resolved_cookie_features(repo_root: Path) -> list[str] | None:
    result = subprocess.run(
        [
            "cargo",
            "metadata",
            "--locked",
            "--format-version",
            "1",
            "--all-features",
        ],
        cwd=repo_root,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(
            "cargo metadata failed while checking cookie 0.16.2 features:\n"
            f"{result.stderr.strip() or result.stdout.strip()}"
        )

    metadata = json.loads(result.stdout)
    return select_resolved_cookie_features(metadata)


class CookieAdvisoryScopeTest(unittest.TestCase):
    def fixture_packages(self) -> list[dict]:
        return [
            {
                "name": "cookie",
                "version": "0.16.2",
                "dependencies": ["time", "version_check"],
            },
            {
                "name": "cookie",
                "version": "0.18.3",
                "dependencies": ["percent-encoding", "time", "version_check"],
            },
            {
                "name": "webdriver",
                "version": "0.53.0",
                "dependencies": ["cookie 0.16.2"],
            },
            {
                "name": "fantoccini",
                "version": "0.22.1",
                "dependencies": ["cookie 0.18.3"],
            },
        ]

    def fixture_metadata(self) -> dict:
        return {
            "packages": [
                {
                    "id": "cookie-0.16.2",
                    "name": "cookie",
                    "version": "0.16.2",
                }
            ],
            "resolve": {
                "nodes": [
                    {
                        "id": "cookie-0.16.2",
                        "features": [],
                    }
                ]
            },
        }

    def test_version_boundary(self) -> None:
        cases = {
            "0.16.2": True,
            "0.18.3-alpha.1": True,
            "0.18.3": False,
            "0.18.4": False,
        }
        for version, expected in cases.items():
            self.assertEqual(is_vulnerable_cookie(version), expected, version)

    def test_lock_scope_accepts_expected_fixture(self) -> None:
        validate_lock_scope(self.fixture_packages())

    def test_extra_vulnerable_cookie_version_fails_closed(self) -> None:
        packages = self.fixture_packages()
        packages.append({"name": "cookie", "version": "0.17.0", "dependencies": []})
        with self.assertRaises(SystemExit):
            validate_lock_scope(packages)

    def test_extra_parent_fails_closed(self) -> None:
        packages = self.fixture_packages()
        packages.append(
            {
                "name": "other-client",
                "version": "1.0.0",
                "dependencies": ["cookie 0.16.2"],
            }
        )
        with self.assertRaises(SystemExit):
            validate_lock_scope(packages)

    def test_missing_webdriver_parent_fails_closed(self) -> None:
        packages = [
            package
            for package in self.fixture_packages()
            if package["name"] != "webdriver"
        ]
        with self.assertRaises(SystemExit):
            validate_lock_scope(packages)

    def test_empty_features_pass(self) -> None:
        validate_features([])

    def test_private_feature_fails_closed(self) -> None:
        with self.assertRaises(SystemExit):
            validate_features(["private"])

    def test_missing_resolve_node_fails_closed(self) -> None:
        with self.assertRaises(SystemExit):
            validate_features(None)

    def test_resolved_cookie_empty_features_pass(self) -> None:
        self.assertEqual(select_resolved_cookie_features(self.fixture_metadata()), [])

    def test_resolved_cookie_missing_features_fails_closed(self) -> None:
        metadata = self.fixture_metadata()
        metadata["resolve"]["nodes"][0].pop("features")
        with self.assertRaisesRegex(SystemExit, "missing the features key"):
            select_resolved_cookie_features(metadata)

    def test_resolved_cookie_null_features_fails_closed(self) -> None:
        metadata = self.fixture_metadata()
        metadata["resolve"]["nodes"][0]["features"] = None
        with self.assertRaisesRegex(SystemExit, "null features"):
            select_resolved_cookie_features(metadata)

    def test_resolved_cookie_non_empty_features_fails_closed(self) -> None:
        metadata = self.fixture_metadata()
        metadata["resolve"]["nodes"][0]["features"] = ["private"]
        with self.assertRaisesRegex(SystemExit, "unexpected features"):
            select_resolved_cookie_features(metadata)

    def test_duplicate_resolved_cookie_nodes_fail_closed(self) -> None:
        metadata = self.fixture_metadata()
        metadata["packages"].append(
            {
                "id": "cookie-0.16.2-duplicate",
                "name": "cookie",
                "version": "0.16.2",
            }
        )
        metadata["resolve"]["nodes"].append(
            {
                "id": "cookie-0.16.2-duplicate",
                "features": [],
            }
        )
        with self.assertRaisesRegex(SystemExit, "exactly one"):
            select_resolved_cookie_features(metadata)


def main() -> None:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(CookieAdvisoryScopeTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise SystemExit("cookie advisory scope self-test failed")

    repo_root = Path(__file__).resolve().parents[2]
    with (repo_root / "Cargo.lock").open("rb") as lock_file:
        packages = tomllib.load(lock_file)["package"]

    validate_lock_scope(packages)
    validate_features(load_resolved_cookie_features(repo_root))
    print(
        "cookie advisory scope: constrained to webdriver 0.53.0 "
        "with empty cookie 0.16.2 features"
    )


if __name__ == "__main__":
    main()
