import time

import pytest

import pigbear_protocol as proto
from pigbear_host.client import RobotClient
from pigbear_host.navigation import DEFAULT_GOAL, NavigationController, default_demo_map


class Loop:
    description = "loop"

    def __init__(self):
        self.incoming = b""
        self.commands = []

    def read(self, size):
        data, self.incoming = self.incoming[:size], self.incoming[size:]
        return data

    def write(self, data):
        msg = proto.StreamParser().feed(data)[0].decode()
        if isinstance(msg, proto.Command):
            self.commands.append(msg)

    def close(self):
        pass

    def queue(self, message):
        self.incoming += proto.encode_message(message, 1)


@pytest.fixture
def session(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    client = RobotClient(navigation=NavigationController(default_demo_map()))
    link = Loop()
    client._attach(link)
    client.set_mode(proto.Mode.MANUAL)
    assert not client.request_arm()
    link.queue(proto.Telemetry(timestamp_ms=10))
    client.set_manual_velocity(.35, -.1)
    assert client.request_arm()
    assert link.commands[-1].arm
    return client, link, clock


def test_feedback_stale_despite_incoming_bytes(session):
    client, link, clock = session
    for offset in (.2, .4, .51):
        clock[0] = 100 + offset
        link.queue(proto.Heartbeat(uptime_ms=1000))
        link.queue(proto.Telemetry(timestamp_ms=10))
        client.tick()
    assert client.status == "link_stale"
    assert not client.arm_requested and not link.commands[-1].arm
    assert not client.request_arm()
    clock[0] += .2
    link.queue(proto.Telemetry(timestamp_ms=910))
    client.tick()
    assert client.status == "connected" and not link.commands[-1].arm
    assert client.linear_setpoint == 0.0


def test_stop_before_close_and_new_session(session):
    client, link, clock = session
    assert client.set_goal(*DEFAULT_GOAL)
    client.disconnect()
    assert not link.commands[-1].arm and link.commands[-1].mode_target == proto.Mode.IDLE
    assert client.records and not client.is_robot_armed
    client._attach(Loop())
    assert not client.records and not client.acks
    assert client.navigation.goal is None and not client.request_arm()
    assert (client.linear_setpoint, client.angular_setpoint) == (0, 0)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_invalid_setpoints_are_atomic(session, value):
    client, _, _ = session
    with pytest.raises(ValueError):
        client.set_manual_velocity(.7, value)
    assert client.linear_setpoint == .35
    with pytest.raises(ValueError):
        client.set_suspension_targets([30, 50, value, 80])
    assert client.suspension_targets_mm == [60] * 4
    assert not client.set_goal(value, 0)


def test_fault_clear_never_sends_arm(session):
    client, link, _ = session
    assert client.request_clear_faults()
    assert link.commands[-1].clear_faults and not link.commands[-1].arm
    assert not client.arm_requested
