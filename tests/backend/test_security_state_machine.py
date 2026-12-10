from trust_engine import update_security_state


def test_update_security_state_immediate_lock():
    session = {"security_state": "NORMAL", "low_trust_count": 0, "high_trust_count": 0}
    state = update_security_state(session, 0.0)
    assert state == "LOCKED"
    assert session["security_state"] == "LOCKED"

def test_update_security_state_escalation():
    session = {"security_state": "NORMAL", "low_trust_count": 0, "high_trust_count": 0}
    
    # 3 low scores -> SUSPICIOUS
    for _ in range(3):
        state = update_security_state(session, 49.0)
    assert state == "SUSPICIOUS"
    
    # 3 low scores -> HIGH_RISK
    for _ in range(3):
        state = update_security_state(session, 49.0)
    assert state == "HIGH_RISK"
    
    # 3 low scores -> LOCKED
    for _ in range(3):
        state = update_security_state(session, 49.0)
    assert state == "LOCKED"

def test_update_security_state_deescalation():
    session = {"security_state": "HIGH_RISK", "low_trust_count": 0, "high_trust_count": 0}
    
    # 2 high scores -> SUSPICIOUS
    for _ in range(2):
        state = update_security_state(session, 55.0)
    assert state == "SUSPICIOUS"
    
    # 2 high scores -> NORMAL
    for _ in range(2):
        state = update_security_state(session, 80.0)
    assert state == "NORMAL"

def test_update_security_state_locked_is_terminal():
    session = {"security_state": "LOCKED", "low_trust_count": 0, "high_trust_count": 0}
    state = update_security_state(session, 100.0)
    assert state == "LOCKED"


def test_update_security_state_ewma_catches_intermittent_passes():
    session = {"security_state": "NORMAL", "low_trust_count": 0, "high_trust_count": 0}
    # A single slightly-above-50 window no longer wipes out low-trust momentum.
    assert update_security_state(session, 25.0) == "NORMAL"
    assert update_security_state(session, 55.0) == "NORMAL"
    assert session["trust_ewma"] < 50.0
    assert update_security_state(session, 30.0) == "SUSPICIOUS"


def test_update_security_state_proctor_flagged_holds_high_risk():
    from trust_engine import is_step_up_required

    session = {"security_state": "HIGH_RISK", "low_trust_count": 0, "high_trust_count": 0, "step_up_flagged": True}
    assert is_step_up_required(session) is False
    # Passive bad windows do not auto-lock once handed to a proctor.
    for _ in range(4):
        assert update_security_state(session, 20.0) == "HIGH_RISK"
    # Passive good windows do not clear a failed phrase flag without PIN/proctor.
    for _ in range(3):
        assert update_security_state(session, 95.0) == "HIGH_RISK"
    # Scripted bot (0.0) still locks immediately.
    assert update_security_state(session, 0.0) == "LOCKED"
