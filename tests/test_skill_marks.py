import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "lib"))
from game_core import make_progression, mark_boxes, marked_skills, spectacle_award


def test_skill_marks_never_advances():
    prog = make_progression("skill-marks")
    assert prog.name == "skill-marks"
    assert prog.advance({}, xp=500, count=1) == {}


def test_skill_marks_awards_nothing():
    award = spectacle_award("legendary", progression_model="skill-marks", xp_to_next=900)
    assert (award["xp"], award["milestone"]) == (0, 0)


def test_boxes_hold_one_bool_per_skill_and_read_a_plain_list():
    sheet = {"skills": {"Tiptoe": 10, "Paddle": 6},
             "secondary_skills": {"Sparkcraft": {"value": 14}}}
    boxes = mark_boxes(sheet, ["tiptoe"])
    assert boxes == {"Tiptoe": True, "Paddle": False, "Sparkcraft": False}
    assert marked_skills({"improvement_marks": boxes}) == ["Tiptoe"]
    assert marked_skills({"improvement_marks": ["Paddle"]}) == ["Paddle"]
