"""The author and his roles are stated the same way everywhere the release states them (R's model:
author, maintainer, copyright holder; AI assistance acknowledged, never an author): the app's
About, CITATION.cff, NOTICE, the licence, the README and the package metadata. The address for
accounts is never a contact and appears nowhere."""

import tomllib
from pathlib import Path

import about

TEACHING = Path(__file__).resolve().parents[1]
REPO = TEACHING.parents[1]
# the release's files: at the top of the public repository; here, in apps/teaching/release
TOP = next(d for d in (REPO, TEACHING / "release") if (d / "LICENSE.md").is_file())
OLD_EMAIL = "sam" + "@samclark.net"       # for account sign-ins only
AI = "Developed with the assistance of Claude (Anthropic)"


def _text(path):
    return path.read_text(encoding="utf-8")


def test_about_states_the_author():
    for piece in (about.NAME, about.ROLES, about.AFFILIATION, about.ORCID, about.EMAIL):
        assert piece in about.ABOUT, piece
    assert about.AI.startswith(AI) and about.AI in about.ABOUT
    assert (about.NAME, about.ORCID, about.EMAIL) == (
        "Samuel J. Clark", "0000-0002-4929-6231", "work@samclark.net")
    assert "The roles are R's" in about.ABOUT


def test_about_is_authors_and_software_only():
    """How to use the app is the Guide's: About has who made it, how to cite it, the licences
    and what this copy runs on."""
    heads = [line[4:] for line in about.ABOUT.splitlines() if line.startswith("### ")]
    assert heads == ["Authors and contributors", "How to cite", "Licence",
                     "Data and software from others", "This copy"]
    rows = dict(about.software())
    assert rows["popsims"] in about.ABOUT and rows["SPEHR metadata"].startswith("SPEHS-")
    assert all(v and v != "not known" for v in rows.values()), rows


def test_citation_file():
    s = _text(TOP / "CITATION.cff")
    assert "family-names: Clark" in s and "given-names: Samuel J." in s
    assert f"https://orcid.org/{about.ORCID}" in s and f"email: {about.EMAIL}" in s
    assert about.AFFILIATION in s and about.AI in s
    from popsims import provenance
    assert f'version: "{provenance.VERSION}"' in s


def test_notice_licence_and_readme():
    notice = _text(TOP / "NOTICE")
    assert f"{about.NAME} ({about.SITE}; ORCID {about.ORCID})" in notice
    assert about.EMAIL in notice and about.EMAIL in _text(TOP / "LICENSE.md")
    readme = _text(TOP / "README.md")
    assert "## Authors and contributors" in readme
    for piece in (about.NAME, about.ROLES, about.AFFILIATION, about.ORCID, about.EMAIL,
                  about.AI):
        assert piece in readme, piece


def test_package_metadata():
    who = [{"name": about.NAME, "email": about.EMAIL}]
    projects = [TEACHING / "desktop" / "pyproject.toml", TEACHING / "pyproject.toml",
                REPO / "python" / "spehs" / "pyproject.toml"]
    for path in (p for p in projects if p.is_file()):       # the public tree has the first only
        project = tomllib.loads(_text(path))["project"]
        assert project["authors"] == who and project["maintainers"] == who, path
    rust = REPO / "engines" / "rust"
    crates = [rust / "Cargo.toml", *sorted((rust / "crates").glob("*/Cargo.toml"))]
    assert len(crates) == 7
    for path in crates:
        package = tomllib.loads(_text(path))["package"]
        assert package["authors"] == [f"{about.NAME} <{about.EMAIL}>"], path


def test_the_account_address_appears_nowhere():
    files = [TOP / n for n in ("CITATION.cff", "NOTICE", "LICENSE.md", "README.md",
                               "STUDENT-GUIDE.md")]
    files += sorted([*(TEACHING / "app").glob("*.py"), *(TEACHING / "app/popsims").glob("*.py")])
    for path in files:
        if path.name != "svd_components.py":
            assert OLD_EMAIL not in _text(path), path
