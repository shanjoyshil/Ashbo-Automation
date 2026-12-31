"""
Tests for Operational Source Files Management.
"""

import io
import pytest
from pathlib import Path
from core.source_files import SourceFileManager, SOURCE_SLOTS
from web.app import create_app


@pytest.fixture
def temp_manager(tmp_path, monkeypatch):
    import core.source_files as csf
    custom_file = tmp_path / "custom_source_slots.json"
    monkeypatch.setattr(csf, "CUSTOM_SLOTS_FILE", custom_file)
    csf._refresh_source_slots()
    mgr = SourceFileManager(storage_dir=tmp_path / "source_files")
    yield mgr
    csf._refresh_source_slots()


@pytest.fixture
def client(tmp_path, monkeypatch):
    import core.source_files as csf
    import web.routes.source_files as sf_routes
    import web.routes.dashboard as dash_routes

    custom_file = tmp_path / "custom_client_slots.json"
    monkeypatch.setattr(csf, "CUSTOM_SLOTS_FILE", custom_file)
    csf._refresh_source_slots()

    isolated_mgr = SourceFileManager(storage_dir=tmp_path / "isolated_source_files")
    monkeypatch.setattr(sf_routes, "manager", isolated_mgr)
    monkeypatch.setattr(dash_routes, "source_manager", isolated_mgr)

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client
    csf._refresh_source_slots()


def test_source_slots_count(temp_manager):
    """Verify all 12 operational slots are configured."""
    slots = temp_manager.get_slots()
    assert len(slots) == 12
    keys = [s["key"] for s in slots]
    assert "prebar_skytech" in keys
    assert "prebar" in keys
    assert "credit_limit_enhancement" in keys
    assert "welcome_call" in keys
    assert "current_balance_individual" in keys
    assert "current_balance_corporate" in keys
    assert "current_balance_others" in keys
    assert "dunning_class_individual" in keys
    assert "dunning_class_corporate" in keys
    assert "dunning_class_others" in keys
    assert "ageing_corporate" in keys
    assert "ageing_non_corporate" in keys


def test_upload_excel_file(temp_manager):
    """Test uploading an Excel file."""
    class DummyFile:
        def __init__(self, filename, content=b"fake-excel-data"):
            self.filename = filename
            self.content = content

        def save(self, path):
            with open(path, "wb") as f:
                f.write(self.content)

    dummy = DummyFile("Prebar_Skytech_Nov.xlsx")
    meta = temp_manager.save_file("prebar_skytech", dummy)
    assert meta["slot_key"] == "prebar_skytech"
    assert meta["stored_filename"] == "prebar_skytech.xlsx"

    # Verify slot reports is_uploaded = True
    slots = temp_manager.get_slots()
    skytech_slot = next(s for s in slots if s["key"] == "prebar_skytech")
    assert skytech_slot["is_uploaded"] is True
    assert skytech_slot["original_filename"] == "Prebar_Skytech_Nov.xlsx"


def test_upload_zip_file(temp_manager):
    """Test uploading a ZIP file."""
    class DummyFile:
        def __init__(self, filename, content=b"fake-zip-data"):
            self.filename = filename
            self.content = content

        def save(self, path):
            with open(path, "wb") as f:
                f.write(self.content)

    dummy = DummyFile("current_balance_ind.zip")
    meta = temp_manager.save_file("current_balance_individual", dummy)
    assert meta["slot_key"] == "current_balance_individual"
    assert meta["stored_filename"] == "current_balance_individual.zip"

    # Delete
    deleted = temp_manager.delete_file("current_balance_individual")
    assert deleted is True

    slots = temp_manager.get_slots()
    ind_slot = next(s for s in slots if s["key"] == "current_balance_individual")
    assert ind_slot["is_uploaded"] is False


def test_reject_invalid_extension(temp_manager):
    """Test rejection of unsupported file types."""
    class DummyFile:
        def __init__(self, filename):
            self.filename = filename

        def save(self, path):
            pass

    dummy = DummyFile("malicious.exe")
    with pytest.raises(ValueError, match="Unsupported file format"):
        temp_manager.save_file("prebar", dummy)


def test_source_files_web_upload_and_download(client):
    """Integration test: upload file via web route and download it."""
    data = {
        "slot_key": "welcome_call",
        "file": (io.BytesIO(b"test csv content,header1,header2\n1,2,3"), "welcome_call_sample.csv"),
    }
    res = client.post("/source-files/upload", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert res.status_code == 200

    # Test download
    dl_res = client.get("/source-files/download/welcome_call")
    assert dl_res.status_code == 200
    assert b"test csv content" in dl_res.data
    assert dl_res.headers.get("Content-Disposition") is not None


def test_filename_pattern_matching():
    """Verify smart matching from filenames to correct slots."""
    from core.source_files import match_filename_to_slot
    assert match_filename_to_slot("Pre_Bar_Report_Skytech.zip") == "prebar_skytech"
    assert match_filename_to_slot("Pre_Bar_Report.csv") == "prebar"
    assert match_filename_to_slot("CREDIT_LIMIT_ENHANCEMENT.xlsx") == "credit_limit_enhancement"
    assert match_filename_to_slot("Welcome_Call_Report.csv") == "welcome_call"
    assert match_filename_to_slot("Current_Balance_Individual.xlsx") == "current_balance_individual"
    assert match_filename_to_slot("Current_Balance_Corporate.csv") == "current_balance_corporate"
    assert match_filename_to_slot("Dunning_Class_Individual.csv") == "dunning_class_individual"
    assert match_filename_to_slot("Ageing_Corporate.xlsx") == "ageing_corporate"
    assert match_filename_to_slot("Ageing_Non_Corporate.csv") == "ageing_non_corporate"


def test_bulk_upload_multi_file(client):
    """Test uploading multiple files simultaneously."""
    data = {
        "bulk_files": [
            (io.BytesIO(b"skytech data"), "Pre_Bar_Skytech.zip"),
            (io.BytesIO(b"enhancement data"), "Credit_Limit_Enhancement.csv"),
        ]
    }
    res = client.post("/source-files/bulk-upload", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert "Bulk Upload Successful" in html


def test_delete_all_files_manager_and_web(client, temp_manager):
    """Test deleting all uploaded source files permanently."""
    class DummyFile:
        def __init__(self, filename, content=b"sample-data"):
            self.filename = filename
            self.content = content

        def save(self, path):
            with open(path, "wb") as f:
                f.write(self.content)

    # Manager-level delete all
    temp_manager.save_file("prebar", DummyFile("prebar.csv"))
    temp_manager.save_file("welcome_call", DummyFile("welcome.csv"))
    assert temp_manager.get_stats()["uploaded_count"] == 2
    deleted_count = temp_manager.delete_all_files()
    assert deleted_count == 2
    assert temp_manager.get_stats()["uploaded_count"] == 0

    # Web-level delete all
    client.post(
        "/source-files/bulk-upload",
        data={
            "bulk_files": [
                (io.BytesIO(b"prebar"), "Pre_Bar_Report.csv"),
                (io.BytesIO(b"welcome"), "Welcome_Call.csv"),
            ]
        },
        content_type="multipart/form-data",
    )
    status_before = client.get("/source-files/status").get_json()
    assert status_before["stats"]["uploaded_count"] == 2

    del_res = client.post("/source-files/delete-all", follow_redirects=True)
    assert del_res.status_code == 200
    assert "no-store" in del_res.headers.get("Cache-Control", "")

    status_after = client.get("/source-files/status").get_json()
    assert status_after["stats"]["uploaded_count"] == 0


def test_multiple_files_per_report_slot_and_combined_generation(tmp_path, monkeypatch):
    """Verify multiple source files can be added to a single report slot, downloaded/deleted individually, and merged cleanly during report generation."""
    import web.routes.source_files as sf_routes
    import web.routes.dashboard as dash_routes
    import web.routes.reports_engine as rep_routes
    from core.rule_engine import RuleEngineManager

    isolated_mgr = SourceFileManager(storage_dir=tmp_path / "isolated_multi")
    isolated_rules = RuleEngineManager(rules_path=tmp_path / "rules.json")
    monkeypatch.setattr(sf_routes, "manager", isolated_mgr)
    monkeypatch.setattr(dash_routes, "source_manager", isolated_mgr)
    monkeypatch.setattr(rep_routes, "source_manager", isolated_mgr)
    monkeypatch.setattr(rep_routes, "rule_manager", isolated_rules)
    monkeypatch.setattr(rep_routes, "OUTPUT_DIR", tmp_path / "out")

    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()

    csv1 = b"MSISDN,CUSTOMER_TYPE,CUST_CLASS\n01811111111,Null,Individual\n"
    csv2 = b"MSISDN,CUSTOMER_TYPE,CUST_CLASS\n01822222222,Null,Individual\n01833333333,Postpaid,Corporate\n"

    # Upload 2 CSV files simultaneously into the SAME 'prebar' report slot
    res = c.post(
        "/source-files/upload",
        data={
            "slot_key": "prebar",
            "file": [
                (io.BytesIO(csv1), "Prebar_Part1.csv"),
                (io.BytesIO(csv2), "Prebar_Part2.csv"),
            ],
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert res.status_code == 200

    # Verify UI displays clean multi-file summary & pills
    dash_html = c.get("/dashboard?team=ir&view=source-files").get_data(as_text=True)
    assert "2 files" in dash_html
    assert "Prebar_Part1.csv" in dash_html
    assert "Prebar_Part2.csv" in dash_html

    status = c.get("/source-files/status").get_json()
    prebar_slot = next(s for s in status["slots"] if s["key"] == "prebar")
    assert prebar_slot["file_count"] == 2
    assert len(prebar_slot["files"]) == 2
    second_id = prebar_slot["files"][1]["file_id"]

    # Combined rule table should merge rows from BOTH files (2 matching Null -> IND rows)
    tbl_res = c.get("/reports-engine/api/table/prebar_null_to_ind")
    assert tbl_res.status_code == 200
    tbl_json = tbl_res.get_json()
    assert tbl_json["total_rows"] == 2
    msisdns = {r["MSISDN"] for r in tbl_json["rows"]}
    assert msisdns == {"8801811111111", "8801822222222"}

    # Individual file download & single-file remove keeps first file intact
    with c.get(f"/source-files/download/prebar/{second_id}") as dl2:
        assert dl2.status_code == 200
        assert b"01822222222" in dl2.data

    del2 = c.post(f"/source-files/delete/prebar/{second_id}", follow_redirects=True)
    assert del2.status_code == 200
    paths_left = isolated_mgr.get_file_paths("prebar")
    assert len(paths_left) == 1

    # Re-run rule -> now only 1 row remains
    tbl_after = c.get("/reports-engine/api/table/prebar_null_to_ind").get_json()
    assert tbl_after["total_rows"] == 1
    assert tbl_after["rows"][0]["MSISDN"] == "8801811111111"


def test_custom_source_slot_lifecycle(client):
    """Test creating, uploading to, and deleting a user-defined custom source slot."""
    # 1. Create a custom slot via POST /source-files/create-slot
    res = client.post(
        "/source-files/create-slot",
        json={
            "name": "Roaming CDR Feed",
            "category": "CDR",
            "description": "Daily roaming mediation files",
            "keywords": ["roaming_cdr", "mediation"],
            "icon": "fa-tower-broadcast",
        },
        headers={"Accept": "application/json"},
    )
    assert res.status_code == 201
    data = res.get_json()
    assert data["success"] is True
    slot_info = data["slot"]
    slot_key = slot_info["key"]
    assert slot_info["name"] == "Roaming CDR Feed"
    assert slot_info["is_custom"] is True

    # 2. Verify slot appears in /source-files/api/slots and dashboard
    slots_res = client.get("/source-files/api/slots")
    assert slots_res.status_code == 200
    all_keys = [s["key"] for s in slots_res.get_json()["slots"]]
    assert slot_key in all_keys

    dash_html = client.get("/dashboard?team=ir&view=source-files").get_data(as_text=True)
    assert "Roaming CDR Feed" in dash_html
    assert "Custom" in dash_html

    # 3. Upload a file to this custom slot
    csv_content = b"MSISDN,CALL_DURATION,CHARGE\n01812345678,120,5.50\n"
    up_res = client.post(
        "/source-files/upload",
        data={
            "slot_key": slot_key,
            "file": (io.BytesIO(csv_content), "Roaming_CDR_Sample.csv"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert up_res.status_code == 200
    dash_html_after = client.get("/dashboard?team=ir&view=source-files").get_data(as_text=True)
    assert "Roaming_CDR_Sample.csv" in dash_html_after

    # 4. Delete the custom slot
    del_res = client.post(f"/source-files/delete-slot/{slot_key}", headers={"Accept": "application/json"})
    assert del_res.status_code == 200
    del_json = del_res.get_json()
    assert del_json["success"] is True

    # 5. Verify it is removed
    slots_after = client.get("/source-files/api/slots").get_json()["slots"]
    assert slot_key not in [s["key"] for s in slots_after]
