from app.services.profile.ids import all_ids, ensure_ids, from_parsed, skill_id
from app.services.profile.schema import (
    Bullet,
    Experience,
    MasterProfileData,
    ParsedResume,
    PExperience,
    PProject,
    PSkill,
)


def _parsed() -> ParsedResume:
    return ParsedResume(
        experience=[
            PExperience(company="Acme", title="Engineer", bullets=["Built X", "", "Shipped Y"]),
            PExperience(company="Globex", title="Intern", bullets=["Wrote tests"]),
        ],
        projects=[PProject(name="Bot", bullets=["Made a bot"])],
        skills=[PSkill(name="Python"), PSkill(name=" python "), PSkill(name="C#")],
    )


def test_from_parsed_assigns_stable_ids() -> None:
    p = from_parsed(_parsed())
    assert [e.id for e in p.experience] == ["exp_1", "exp_2"]
    assert [b.id for b in p.experience[0].bullets] == ["exp_1.b1", "exp_1.b2"]  # empty bullet dropped
    assert p.projects[0].id == "proj_1"
    assert p.projects[0].bullets[0].id == "proj_1.b1"
    assert [s.id for s in p.skills] == ["skill:python", "skill:c#"]  # deduplicated


def test_edit_keeps_ids_and_never_reuses_retired_ones() -> None:
    v1 = from_parsed(_parsed())
    retired = all_ids(v1)
    v2 = v1.model_copy(deep=True)
    # Delete Acme (exp_1), add a new role and a new bullet on Globex.
    v2.experience = [v2.experience[1], Experience(company="Initech", title="SWE")]
    v2.experience[0].bullets.append(Bullet(text="New achievement"))
    out = ensure_ids(v2, previously_used=retired)
    assert out.experience[0].id == "exp_2"  # kept
    assert out.experience[1].id == "exp_3"  # exp_1 is retired, not reused
    assert [b.id for b in out.experience[0].bullets] == ["exp_2.b1", "exp_2.b2"]


def test_duplicate_or_malformed_ids_are_reassigned() -> None:
    data = MasterProfileData(
        experience=[
            Experience(id="exp_1", company="A", title="T", bullets=[Bullet(id="exp_1.b1", text="a"),
                                                                     Bullet(id="exp_1.b1", text="b")]),
            Experience(id="exp_1", company="B", title="T"),
            Experience(id="hacked", company="C", title="T"),
        ]
    )
    out = ensure_ids(data)
    ids = [e.id for e in out.experience]
    assert ids[0] == "exp_1"
    assert len(set(ids)) == 3 and "hacked" not in ids
    assert [b.id for b in out.experience[0].bullets] == ["exp_1.b1", "exp_1.b2"]


def test_skill_id_slug() -> None:
    assert skill_id("Node.js") == "skill:node.js"
    assert skill_id("Machine Learning") == "skill:machine-learning"
