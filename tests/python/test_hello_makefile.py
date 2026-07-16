"""Regression guards on src/controller/hello/Makefile.

These tests parse the Makefile text rather than running `make` end-to-end:
we don't need an arm-none-eabi-gcc toolchain present for CI Python jobs,
and the invariants we care about (dep tracking, fresh-clone guard) are
text-level — a Makefile edit that removed them would be a regression we
want to catch in the cheapest way possible.

Background:
- #37 (B8): fresh-clone `make compile-check` used to fail with a generic
  "pm32f4xx.h: No such file or directory" instead of a friendly error
  pointing the user at the unzip command. `compile-check` must depend on
  `verify-vendor` so the friendly message runs first.
- #38 (B9): header-dep tracking (-MMD -MP + -include *.d). Without it,
  editing pm32f4xx_conf.h would not trigger a rebuild of main.o, silently
  linking a stale object.
"""
from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MAKEFILE = REPO_ROOT / "src" / "controller" / "hello" / "Makefile"


@pytest.fixture(scope="module")
def makefile_text() -> str:
    assert MAKEFILE.exists(), (
        f"expected hello Makefile at {MAKEFILE} — has the project layout moved?"
    )
    # Explicit encoding — the Makefile contains Chinese (e.g. the
    # "PM32F407pack包和例程.zip" unzip hint) and em-dash punctuation, so
    # Path.read_text() with the platform default encoding would raise
    # UnicodeDecodeError on hosts where the locale isn't UTF-8 (CI runners
    # with C.UTF-8 are fine, a Windows laptop with cp932/cp950 is not).
    return MAKEFILE.read_text(encoding="utf-8", errors="strict")


# ---------- #38 B9 : header-dep tracking ----------

def test_cflags_has_mmd_mp(makefile_text: str) -> None:
    """-MMD makes GCC emit a .d dep file alongside every .o; -MP adds
    phony header targets so renaming a header doesn't break the build.
    Without both flags, a header edit does not trigger main.o rebuild."""
    assert "-MMD" in makefile_text, (
        "hello/Makefile is missing `-MMD` in CFLAGS — header edits will not "
        "trigger object rebuild. See issue #38."
    )
    assert "-MP" in makefile_text, (
        "hello/Makefile is missing `-MP` in CFLAGS — renaming a header would "
        "break make. See issue #38."
    )


def test_includes_generated_dep_files(makefile_text: str) -> None:
    """`-include $(OBJS:.o=.d)` (or equivalent -include *.d) makes make
    consume the .d dep files emitted by -MMD. Without this line, the .d
    files are produced but ignored, defeating the whole point."""
    # Accept either pattern — the expanded-from-OBJS form or a plain glob.
    has_include = (
        "-include $(OBJS:.o=.d)" in makefile_text
        or "-include *.d" in makefile_text
    )
    assert has_include, (
        "hello/Makefile doesn't `-include` the .d dep files — the emitted "
        "deps are ignored and stale objects will silently link. See #38."
    )


# ---------- #37 B8 : fresh-clone friendly error ----------

def test_verify_vendor_target_exists(makefile_text: str) -> None:
    """The refactor splits `verify-deps` into `verify-vendor` (cheap) +
    `verify-p3-files` (startup + ld). `compile-check` can then depend on
    just `verify-vendor`, giving a friendly error BEFORE the compile fails
    on missing CMSIS headers."""
    assert "\nverify-vendor:" in makefile_text, (
        "hello/Makefile is missing a `verify-vendor` target — fresh-clone "
        "users see a cryptic `pm32f4xx.h: No such file or directory` instead "
        "of the friendly unzip hint. See #37."
    )


def test_compile_check_depends_on_verify_vendor(makefile_text: str) -> None:
    """`compile-check` is the target first-time contributors hit. Its
    prerequisite list must include `verify-vendor` so the friendly error
    runs before GCC blows up on missing headers."""
    # Find the compile-check rule line.
    for line in makefile_text.splitlines():
        if line.startswith("compile-check:"):
            deps = line.split(":", 1)[1]
            assert "verify-vendor" in deps, (
                f"compile-check rule `{line.strip()}` doesn't depend on "
                f"`verify-vendor` — fresh clone will see cryptic GCC errors "
                f"instead of the friendly unzip hint. See #37."
            )
            return
    pytest.fail("hello/Makefile has no `compile-check:` target line")


def test_vendor_has_firstword_fallback(makefile_text: str) -> None:
    """Two legitimate vendor locations exist:
      1. <repo>/vendor/PM32F407_pack  (CLAUDE.md §5 canonical path)
      2. src/controller/hello/vendor/PM32F407_pack  (local drift artifact,
         kept for CI convenience — see issue #37 discussion)
    `$(firstword $(wildcard …) $(wildcard …))` picks whichever exists so
    the Makefile Just Works in both layouts.

    The earlier assertion `"firstword" in makefile_text` was too loose —
    it would pass even if the real `VENDOR := $(firstword ...)` line
    got removed, as long as the word "firstword" stayed somewhere in a
    comment. Anchor instead to the actual recipe pattern.
    """
    import re
    pattern = re.compile(
        r"^\s*VENDOR\s*:=\s*\$\(\s*firstword",
        re.MULTILINE,
    )
    assert pattern.search(makefile_text), (
        "hello/Makefile's VENDOR assignment doesn't use "
        "`$(firstword …)` with wildcard candidates — fresh clones with "
        "a different vendor layout will fail. See #37."
    )


def test_verify_vendor_error_mentions_unzip(makefile_text: str) -> None:
    """The friendly error message should give a copy-pasteable remediation,
    otherwise it's no better than the GCC error it replaces."""
    # Restrict the match to the verify-vendor recipe area so we don't
    # accidentally count e.g. a comment elsewhere.
    section = makefile_text.split("verify-vendor:", 1)
    assert len(section) == 2, "verify-vendor: not found"
    recipe_region = section[1][:1500]  # first ~1.5 KB after the target
    assert "unzip" in recipe_region, (
        "verify-vendor error recipe doesn't mention `unzip` — the whole "
        "point of the target is to guide the user to the fix. See #37."
    )
    assert "PM32F407_pack" in recipe_region, (
        "verify-vendor error recipe doesn't mention the target directory "
        "`PM32F407_pack` — copy-paste remediation is broken. See #37."
    )
