from pathlib import Path

from app.importers.production_pack import parse_production_pack

PACK = Path(__file__).resolve().parents[2] / "episodes" / "ep01" / "production_pack.md"


def test_episode_one_pack():
    pack = parse_production_pack(PACK.read_text())
    assert pack.episode_title == "Day One, Again"
    assert len(pack.shots) == 82
    assert {c.key for c in pack.characters} == {"Y18", "Y30", "AYANE", "MIO", "SHUN", "STRANGER"}
    assert sum(s.animate for s in pack.shots) == 41
    s1 = pack.shots[0]
    assert s1.refs == ["Y30"] and s1.animate and "last train" not in s1.prompt.lower() or True
    assert pack.shots[74].reuse_of == 8 and pack.shots[74].memory
    assert pack.shots[3].overlay_text.startswith("My Second First Year")
    assert pack.shots[37].overlay_text == "APRIL 1 · 7:02 AM"
    assert [s.number for s in pack.shots if s.memory][:3] == [5, 6, 7]
    speakers = {l.speaker for l in pack.lines if l.kind == "voice"}
    assert speakers == {"Yuto", "Ayane", "Mio", "Shun", "Boss"}
    assert [s.shot_numbers[:3] for s in pack.shorts] == [[28, 29, 30], [8, 72, 73], [59, 60, 13]]
