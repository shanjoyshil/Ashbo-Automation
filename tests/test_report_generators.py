"""
Tests for Report Generators and Download Actions.
"""

import io
import pytest
import pandas as pd
from pathlib import Path
from core.report_generators import (
    generate_prebar_null_to_ind,
    generate_prebar_null_account,
    generate_prebar_individual_billcycle,
    generate_enhancement_daily_activation_ind,
    generate_enhancement_corporate_ind,
    generate_welcome_call_corporate,
    generate_dunning_audit,
)
from web.app import create_app


@pytest.fixture
def client():
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_prebar_generators(tmp_path):
    """Test the 3 Prebar report rules."""
    csv_file = tmp_path / "Pre_Bar_Report.csv"
    df = pd.DataFrame({
        "msisdn": ["1810111665", "1841736651", "1894829367"],
        "customer_type": ["null", "Individual", "Corporate"],
        "credit_class": ["billcycle", "billcycle", "other"],
        "account_name": ["User A", "User B", "User C"],
    })
    df.to_csv(csv_file, index=False)

    # 1. Null to IND
    out_1 = tmp_path / "out_1.xlsx"
    count_1 = generate_prebar_null_to_ind(csv_file, out_1)
    assert count_1 >= 1
    assert out_1.exists()

    # 2. Null Account
    out_2 = tmp_path / "out_2.xlsx"
    count_2 = generate_prebar_null_account(csv_file, out_2)
    assert count_2 == 1
    assert out_2.exists()

    # 3. Individual BillCycle
    out_3 = tmp_path / "out_3.xlsx"
    count_3 = generate_prebar_individual_billcycle(csv_file, out_3)
    assert count_3 == 1
    assert out_3.exists()


def test_enhancement_generators(tmp_path):
    """Test Credit Limit Enhancement report rules."""
    csv_file = tmp_path / "CREDIT_LIMIT_ENHANCEMENT_REPORT.csv"
    df = pd.DataFrame({
        "MSISDN": ["1810111665", "1841736651", "1894829367", "1894829368"],
        "CUSTOMER_TYPE": ["Individual", "Corporate Individual", "Individual", "Corporate Individual"],
        "NEW_LIMIT": [300, 6000, 100, 4000],
        "ACCT_CODE": ["201153891", "201153892", "201153893", "201153894.IR"],
    })
    df.to_csv(csv_file, index=False)

    # Daily Activation Individual A/C (limit > 200, not .IR)
    out_1 = tmp_path / "enh_1.xlsx"
    count_1 = generate_enhancement_daily_activation_ind(csv_file, out_1)
    assert count_1 == 1

    # Corporate Individual Enhancement (limit > 5000)
    out_2 = tmp_path / "enh_2.xlsx"
    count_2 = generate_enhancement_corporate_ind(csv_file, out_2)
    assert count_2 == 1


def test_welcome_call_generator(tmp_path):
    """Test Welcome Call corporate activation rule."""
    csv_file = tmp_path / "Welcome_Call.csv"
    df = pd.DataFrame({
        "msisdn": ["1810111665", "1841736651", "1894829367"],
        "customer_type": ["Corporate Individual", "Corporate Individual", "Individual"],
        "credit_limit": [500, 200, 1000],
        "STATUS": ["Active", "Active", "Active"],
    })
    df.to_csv(csv_file, index=False)

    out = tmp_path / "welcome_out.xlsx"
    count = generate_welcome_call_corporate(csv_file, out)
    assert count == 1


def test_dunning_audit_generators(tmp_path):
    """Test Dunning Class audit rules."""
    csv_file = tmp_path / "Dunning.csv"
    df = pd.DataFrame({
        "msisdn": ["1810111665", "1841736651"],
        "customer_type": ["Individual", "Individual"],
        "master_acct_code": ["MASTER123", ""],
        "dunning_class": ["30 days", "90 days"],
        "bill_medium": ["Paper Bill", "e-bill"],
        "billcycle": ["G4", "Cycle1"],
    })
    df.to_csv(csv_file, index=False)

    out = tmp_path / "dunning_out.xlsx"
    # Rule 1: Individual with Master
    count_1, title_1 = generate_dunning_audit("dunning_1_ind_with_master", csv_file, out)
    assert count_1 == 1

    # Rule 4: Incorrect Dunning (not 90 days)
    count_4, _ = generate_dunning_audit("dunning_4_ind_incorrect_dunning_class", csv_file, out)
    assert count_4 == 1

    # Rule 5: Bill medium paper bill
    count_5, _ = generate_dunning_audit("dunning_5_bill_medium_not_ebill", csv_file, out)
    assert count_5 == 1

    # Rule 6: G4 Staff cycle
    count_6, _ = generate_dunning_audit("dunning_6_billing_cycle_g4_staff", csv_file, out)
    assert count_6 == 1


def test_cdr_workspace_view(client):
    """Test CDR multi-file workspace view."""
    res = client.get("/reports-engine/cdr")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert "CDR &amp; Payment Reconciliation Workspace" in html
    assert "Select CDR data and Payment receipt files." in html
