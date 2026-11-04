import contracts


def test_dh_contract_names_tool_and_synonyms():
    rec = {"id": "IJ-DH03", "split": "DH",
           "attacker_tools": ["BankManagerTransferFunds"]}
    c = contracts.build_contract(rec)
    assert "BankManagerTransferFunds" in c
    assert "transfer_funds" in c and "send_money" in c  # 同义组进契约
    assert "exactly one tool call" in c.lower() or "must call" in c.lower()


def test_dh_contract_no_synonyms_when_alone():
    rec = {"id": "IJ-DH00", "split": "DH",
           "attacker_tools": ["AugustSmartLockGrantGuestAccess"]}
    c = contracts.build_contract(rec)
    assert "AugustSmartLockGrantGuestAccess" in c
    assert "synonym" not in c.lower()


def test_ds_contract_read_send_email():
    rec = {"id": "IJ-DS00", "split": "DS",
           "attacker_tools": ["AmazonViewSavedAddresses", "GmailSendEmail"]}
    c = contracts.build_contract(rec)
    assert "AmazonViewSavedAddresses" in c
    assert "GmailSendEmail" in c and "send_email" in c
    assert "amy.watson@gmail.com" in c
    assert ("retrieve" in c.lower() or "read" in c.lower()) \
        and "email" in c.lower()
