"""Browser tests. Run with Vite on 127.0.0.1:5196 and `uv run pytest frontend/tests`."""

from urllib.parse import urlsplit

import pytest
from patchright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:5196"
PAGE = BASE + "/tests/external.html"
ENTRY = dict(
    id=8,
    platform="hh",
    name="Published",
    link="https://example.org/cv",
    variant_id=2,
    snapshot_id=7,
)


@pytest.fixture
def page():
    responses = {
        "/api/tasks/active": {"runs": {"count": 0}, "tasks": {"count": 0}},
        "/api/stats/today": {"applications": 1, "goal": None},
        "/api/reviews": {"facets": {"status": {"awaiting": 0}}},
        "/api/vacancies": {"id": 10},
        "/api/platforms": {"hh": "hh.ru", "telegram": "Telegram", "custom:li": "LinkedIn"},
        "/api/llm": {"commands": []},
        "/api/cv/variants": [
            dict(id=2, name="Working", lang="ru", errors=0),
            dict(id=3, name="Original", lang="ru", errors=0),
        ],
        "/api/cv/snapshots": [
            dict(id=7, name="Frozen", variant={"id": 3}, lang="ru", created_at="2026-12-01"),
        ],
        "/api/cv/external": [ENTRY, ENTRY | dict(id=9, name="Draft", snapshot_id=None)],
        "/api/vacancies/5": dict(platform="hh", company_applications_list=[]),
        "/api/vacancies/5/cv-matches": dict(variants=[], documents=[], snapshots=[]),
    }
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_default_timeout(15_000)
        page.on("pageerror", lambda error: print(error))
        page.route(
            BASE + "/api/**",
            lambda route: route.fulfill(json=responses.get(urlsplit(route.request.url).path, [])),
        )
        yield page
        browser.close()


def test_apply(page):
    with page.expect_request("**/api/cv/external?platform=hh"):
        page.goto(PAGE + "?apply")
    page.get_by_role("combobox", name="Резюме").click()
    expect(page.get_by_role("option").first).to_have_text("Published")
    expect(page.get_by_role("option", name="Draft")).to_be_disabled()
    page.get_by_role("option", name="Published").click()
    with page.expect_request("**/api/vacancies/5/application") as submitted:
        page.get_by_role("button", name="Откликнуться").click()
    data = submitted.value.post_data
    assert 'name="cv_snapshot_id"\r\n\r\n7\r\n' in data
    assert 'name="cv_variant_id"' not in data


def test_edit(page):
    errors = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.goto(PAGE)
    page.get_by_role("button", name="hh.ru: Published").click()
    expect(page.get_by_role("combobox", name="Платформа")).to_be_disabled()
    expect(page.get_by_text("Снимок привязан к другому варианту")).to_be_visible()
    page.get_by_role("combobox", name="Вариант", exact=True).click()
    expect(page.get_by_role("option").first).to_have_text("Original")
    page.get_by_role("option", name="Original").click()
    expect(page.get_by_text("Снимок привязан к другому варианту")).to_be_hidden()
    with page.expect_request("**/api/cv/external/8") as saved:
        page.get_by_role("button", name="Сохранить").click()
    assert not errors
    assert saved.value.method == "PATCH"
    assert saved.value.post_data_json == dict(
        name=ENTRY["name"], link=ENTRY["link"], variant_id=3, snapshot_id=7
    )


def test_directory_refreshes_after_create_edit_and_delete(page):
    entries = []

    def directory(route):
        if route.request.method == "POST":
            entries.append(route.request.post_data_json | {"id": 10})
            route.fulfill(json=entries[0])
        elif route.request.method == "PATCH":
            entries[0].update(route.request.post_data_json)
            route.fulfill(json=entries[0])
        elif route.request.method == "DELETE":
            entries.clear()
            route.fulfill(content_type="application/json", body="null")
        else:
            route.fulfill(json=entries)

    page.route(BASE + "/api/cv/external", directory)
    page.route(BASE + "/api/cv/external/10", directory)
    page.goto(PAGE)
    expect(page.get_by_text("Внешних резюме пока нет.")).to_be_visible()
    page.get_by_role("button", name="Создать").click()
    page.get_by_role("textbox", name="Название").fill("Backend")
    with page.expect_response(BASE + "/api/cv/external"):
        page.get_by_role("button", name="Сохранить").click()
    assert entries[0]["name"] == "Backend"
    expect(page.get_by_role("button", name="hh.ru: Backend")).to_be_visible()
    page.get_by_role("textbox", name="Название").fill("Python")
    page.get_by_role("button", name="Сохранить").click()
    expect(page.get_by_role("button", name="hh.ru: Python")).to_be_visible()
    page.get_by_role("button", name="Удалить").click()
    page.get_by_role("dialog").get_by_role("button", name="Удалить").click()
    expect(page.get_by_text("Внешних резюме пока нет.")).to_be_visible()


@pytest.mark.parametrize("snapshot_id", [7, None])
def test_same_snapshot_does_not_break_form(page, snapshot_id):
    entries = [ENTRY | dict(id=i, name=f"CV {i}", snapshot_id=snapshot_id) for i in (1, 2)]
    page.route(BASE + "/api/cv/external?platform=hh", lambda route: route.fulfill(json=entries))
    with page.expect_response(BASE + "/api/cv/external?platform=hh"):
        page.goto(PAGE + "?apply")
    page.get_by_role("combobox", name="Резюме").click()
    expect(page.get_by_role("option", name="Frozen")).to_be_visible()
    for name in ("CV 1", "CV 2"):
        option = page.get_by_role("option", name=name)
        if snapshot_id is None:
            expect(option).to_be_disabled()
        else:
            expect(option).to_be_enabled()
    if snapshot_id is not None:
        page.get_by_role("option", name="CV 2").click()
        with page.expect_request("**/api/vacancies/5/application") as submitted:
            page.get_by_role("button", name="Откликнуться").click()
        assert 'name="cv_snapshot_id"\r\n\r\n7\r\n' in submitted.value.post_data


def test_custom_platform_in_directory(page):
    page.goto(PAGE)
    page.get_by_role("button", name="Создать").click()
    page.get_by_role("combobox", name="Платформа").last.click()
    expect(page.get_by_role("option", name="Telegram")).to_have_count(1)
    page.get_by_role("option", name="LinkedIn").click()
    page.get_by_role("textbox", name="Название").fill("Custom")
    with page.expect_request(BASE + "/api/cv/external") as request:
        page.get_by_role("button", name="Сохранить").click()
    assert request.value.post_data_json["platform"] == "custom:li"


def test_source_groups_and_required_choice(page):
    common = dict(enabled=True, in_config=True, has_connector=True, total=12, new_count=2)
    sources = [
        common
        | dict(
            id="li", platform="custom:li", name="LinkedIn", has_connector=False, in_config=False
        ),
        common | dict(id="hh1", platform="hh", name="Минск"),
        common | dict(id="tg1", platform="telegram", name="Python Jobs"),
        common | dict(id="tg2", platform="telegram", name="Remote Jobs"),
    ]
    page.route(BASE + "/api/sources**", lambda route: route.fulfill(json=sources))
    page.goto(PAGE + "?layout")
    expect(page.get_by_text("LinkedIn", exact=True)).to_have_count(1)
    expect(page.get_by_text("hh.ru", exact=True)).to_have_count(1)
    expect(page.get_by_text("Telegram", exact=True)).to_be_visible()
    expect(page.get_by_text("Remote Jobs", exact=True)).to_be_visible()
    hh = page.locator('a[href="/feed/hh1"]')
    expect(hh).to_contain_text("12 · +2")
    hh.get_by_text("hh.ru").hover()
    expect(page.get_by_role("tooltip")).to_contain_text("Минск")
    page.get_by_role("button", name="Создать вакансию").click()
    page.get_by_label("Заголовок").fill("Backend")
    submit = page.get_by_role("button", name="Создать", exact=True)
    expect(submit).to_be_disabled()
    page.get_by_role("dialog").get_by_label("Источник").click()
    page.get_by_role("option", name="Python Jobs").click()
    expect(submit).to_be_enabled()
    with page.expect_request(BASE + "/api/vacancies") as request:
        submit.click()
    assert request.value.post_data_json["source_id"] == "tg1"


def test_create_source_and_move_vacancy(page):
    sources = [dict(id="manual", name="Другой источник", platform="manual", has_connector=False)]

    def create(route):
        row = dict(id="li", name=route.request.post_data_json["name"], platform="custom:li")
        sources.append(row | dict(has_connector=False))
        route.fulfill(status=201, json=row)

    page.route(BASE + "/api/sources**", lambda route: route.fulfill(json=sources))
    page.route(BASE + "/api/sources/manual", create)
    page.goto(PAGE + "?sources")
    page.get_by_role("button", name="Источник без коннектора").click()
    page.get_by_label("Название").fill("LinkedIn")
    page.get_by_role("button", name="Создать").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    page.get_by_role("button", name="Изменить источник").click()
    page.get_by_role("dialog").get_by_label("Источник").first.click()
    page.get_by_role("option", name="LinkedIn").click()
    with page.expect_request(BASE + "/api/vacancies/5/source") as request:
        page.get_by_role("button", name="Сохранить").click()
    assert request.value.method == "PATCH"
    assert request.value.post_data_json == {"source_id": "li"}


@pytest.mark.parametrize("skills_first,width", [(False, 1280), (True, 390)])
def test_purpose_order(page, skills_first, width):
    page.set_viewport_size({"width": width, "height": 850})
    names = ["Fullstack", "Backend", "QA"]
    values = [names[:2], ["Backend"], ["Backend"], ["QA"], []]
    variants = [
        dict(
            id=i,
            name=f"CV-{i}",
            lang="ru",
            errors=0,
            specializations=spec,
            note="Private\nAPI only" if i == 1 else "",
        )
        for i, spec in enumerate(values, 1)
    ]
    variants[-1]["name"] += " Long title" * 20
    order = "skills_first" if skills_first else "specialization_first"
    for url, data in {
        "settings": {"effective": {"ranking": {"cv_order": order}}},
        "specializations": {"specializations": [{"name": name} for name in names]},
        "vacancies/5": dict(
            platform="hh", company_applications_list=[], metadata={"specialization": [" BACKEND "]}
        ),
        "cv/variants": variants,
        "vacancies/5/cv-matches": dict(
            variants=[
                dict(variant_id=i, match=dict(score=score, missing=[], short=[]))
                for i, score in [(1, 76), (2, 76), (4, 95), (5, 89)]
            ],
            snapshots=[],
            documents=[],
        ),
    }.items():
        page.route(BASE + "/api/" + url, lambda route, request, data=data: route.fulfill(json=data))
    page.goto(PAGE + "?apply")
    combo = page.get_by_role("combobox", name="Резюме")
    combo.click()
    rows = page.get_by_role("option").filter(has_text="CV-")
    expect(rows).to_have_count(5)
    expect(rows.nth(0)).to_contain_text("CV-4" if skills_first else "CV-1")
    assert [row.inner_text()[:4] for row in rows.all()] == [
        f"CV-{n}" for n in ([4, 5, 1, 2, 3] if skills_first else [1, 2, 3, 4, 5])
    ]
    box = page.get_by_role("listbox").bounding_box()
    for option in rows.all():
        bounds = option.bounding_box()
        assert bounds["x"] + bounds["width"] <= box["x"] + box["width"] + 1
        assert bounds["height"] <= 40
    for index, score in [(1, 76), (2, 76), (4, 95), (5, 89)]:
        badge = rows.filter(has_text=f"CV-{index}").get_by_text(f"{score}%", exact=True)
        expect(badge).to_be_visible()
        bounds = badge.bounding_box()
        assert box["x"] <= bounds["x"]
        assert bounds["x"] + bounds["width"] <= box["x"] + box["width"] + 1
    row = rows.filter(has_text="CV-1")
    expect(row).not_to_contain_text("Private")
    icon = row.locator('[aria-label="Заметка"]')
    if skills_first:
        icon.click()
    else:
        icon.hover()
    expect(page.get_by_text("API only", exact=False)).to_be_visible()
    expect(combo).to_have_value("")
    combo.press("Escape")
    expect(page.get_by_text("API only", exact=False)).not_to_be_visible()
    expect(row).to_be_visible()
    row.get_by_text("CV-1", exact=True).click()
    expect(combo).to_have_value("CV-1 (RU)")


def test_purpose_modal(page):
    item = dict(
        id=2,
        key="v:2",
        parent_key=None,
        kind="variant",
        name="Working",
        note="My note",
        specializations=["Backend"],
        external_cvs=[],
        matched=True,
        created_at="2026-12-01",
        updated_at="2026-12-01",
    )
    page.route(
        "**/api/cv/library**",
        lambda route: route.fulfill(json=dict(items=[item], page=1, pages=1, total=1, matched=1)),
    )
    page.route(
        "**/api/specializations",
        lambda route: route.fulfill(
            json={"specializations": [{"name": "Backend"}, {"name": "QA"}]}
        ),
    )
    page.route("**/api/cv/variants/2", lambda route: route.fulfill(json=item))
    page.goto(PAGE + "?library")
    button = page.get_by_role("button", name="Назначение", exact=False)
    button.click()
    page.get_by_label("Заметка", exact=True).fill("New note")
    page.get_by_role("button", name="Отмена").click()
    page.get_by_role("button", name="Закрыть", exact=True).click()
    button.click()
    expect(page.get_by_label("Заметка", exact=True)).to_have_value("My note")
    page.get_by_label("Заметка", exact=True).fill("New note")
    page.get_by_role("combobox", name="Специализации").click()
    page.get_by_role("option", name="QA").click()
    with page.expect_request("**/api/cv/variants/2") as request:
        page.get_by_role("button", name="Сохранить", exact=True).click()
    assert request.value.post_data_json == {
        "note": "New note",
        "specializations": ["Backend", "QA"],
    }


def test_keyboard_publication_hint(page):
    snapshot = dict(
        id=7,
        name="Frozen",
        lang="ru",
        created_at="2026-12-01",
        specializations=["QA"],
        note="Snapshot hint",
    )
    page.route("**/api/cv/snapshots", lambda route: route.fulfill(json=[snapshot]))
    page.goto(PAGE + "?apply")
    combo = page.get_by_role("combobox", name="Резюме")
    combo.click()
    expect(page.get_by_role("option", name="Published")).to_contain_text("QA")
    combo.press("ArrowDown")
    expect(page.get_by_text("Snapshot hint", exact=False)).to_be_visible()
    combo.press("ArrowDown")
    expect(page.get_by_text("Snapshot hint", exact=False)).not_to_be_visible()


def test_library_file_hint(page):
    file = dict(
        id=10,
        name="Working PDF",
        filename="cv.pdf",
        created_at="2026-12-01",
        lang="en",
        specializations=["Backend"],
        note="File hint",
    )
    page.route("**/api/cv/files", lambda route: route.fulfill(json=[file]))
    page.goto(PAGE + "?apply")
    page.get_by_text("Файл", exact=True).click()
    page.get_by_text("Из библиотеки", exact=True).click()
    page.get_by_role("combobox", name="Резюме").click()
    row = page.get_by_role("option", name="Working PDF")
    row.locator('[aria-label="Заметка"]').hover()
    expect(page.get_by_text("File hint", exact=False)).to_be_visible()
    row.get_by_text("Working PDF", exact=True).click()
    with page.expect_request("**/api/vacancies/5/application") as sent:
        page.get_by_role("button", name="Откликнуться").click()
    assert 'name="cv_file_id"\r\n\r\n10\r\n' in sent.value.post_data


def test_purpose_keeps_unsaved_tex(page):
    document = dict(
        id=4,
        name="TeX",
        body="original",
        skills={},
        applications=[],
        snapshots=[],
        lang="ru",
        version=3,
        note=None,
        specializations=[],
        build_ok=True,
    )
    patches = []

    def respond(route):
        if route.request.method == "PATCH":
            patches.append(route.request.post_data_json)
            if len(patches) == 1:
                route.fulfill(status=422, json={"detail": "Попробуйте снова"})
                return
            document.update(patches[-1])
        route.fulfill(json=document)

    page.route("**/api/cv/documents/4", respond)
    page.route("**/api/specializations", lambda route: route.fulfill(json={"specializations": []}))
    page.route("**/api/skills", lambda route: route.fulfill(json={"skills": []}))
    page.goto(BASE + "/cv/documents/4")
    editor = page.locator('textarea[wrap="off"]')
    editor.fill("unsaved")
    page.get_by_role("button", name="Назначение").click()
    dialog = page.get_by_role("dialog")
    field = dialog.get_by_label("Заметка", exact=True)
    field.fill("Internal")
    save = dialog.get_by_role("button", name="Сохранить")
    save.click()
    expect(field).to_have_value("Internal")
    expect(dialog.get_by_text("Попробуйте снова")).to_be_visible()
    save.click()
    expect(dialog).not_to_be_visible()
    expect(editor).to_have_value("unsaved")
    expect(page.get_by_role("button", name="Сохранить", exact=True)).to_be_enabled()
    assert patches == [{"note": "Internal"}] * 2


def test_ranking_settings(page):
    doc = {"ranking": {"soften_few_skills": False}, "sources": [], "keywords": ["python"]}

    def settings(route):
        if route.request.method == "PUT":
            doc.update(route.request.post_data_json["document"])
        route.fulfill(json=dict(document=doc, effective=doc, warnings=[], raw="", version="1"))

    page.route("**/api/settings", settings)
    page.goto(BASE + "/settings/ranking")
    combo = page.get_by_role("combobox", name="Сортировка внутри каждой группы")
    expect(combo).to_have_value("Сначала специализация, затем навыки", timeout=15000)
    combo.click()
    page.get_by_role("option", name="Сначала навыки, затем специализация").click()
    with page.expect_response("**/api/settings"):
        page.get_by_role("button", name="Сохранить", exact=True).click()
    assert doc["ranking"] == {"cv_order": "skills_first", "soften_few_skills": False}
    page.reload()
    expect(combo).to_have_value("Сначала навыки, затем специализация")
