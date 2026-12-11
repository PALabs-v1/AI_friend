"""`app/session_tickets.py`: one-time WebSocket tickets (ANI-12)."""

from app.session_tickets import TicketStore


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_ticket_is_accepted_once():
    store = TicketStore()
    ticket = store.mint()
    assert store.consume(ticket) is True
    assert store.consume(ticket) is False


def test_ticket_expires_after_ttl():
    clock = _Clock()
    store = TicketStore(ttl_seconds=30.0, clock=clock)
    ticket = store.mint()
    clock.now += 30.0
    assert store.consume(ticket) is False


def test_ticket_just_inside_ttl_is_accepted():
    clock = _Clock()
    store = TicketStore(ttl_seconds=30.0, clock=clock)
    ticket = store.mint()
    clock.now += 29.9
    assert store.consume(ticket) is True


def test_empty_and_unknown_tickets_are_rejected():
    store = TicketStore()
    assert store.consume(None) is False
    assert store.consume("") is False
    assert store.consume("never-minted") is False


def test_outstanding_tickets_are_capped():
    clock = _Clock()
    store = TicketStore(max_outstanding=3, clock=clock)
    tickets = []
    for _ in range(5):
        tickets.append(store.mint())
        clock.now += 1.0
    assert len(store) == 3
    # The two oldest were dropped to make room; the newest three still work.
    assert store.consume(tickets[0]) is False
    assert store.consume(tickets[1]) is False
    assert all(store.consume(t) for t in tickets[2:])


def test_expired_tickets_are_pruned_on_mint():
    clock = _Clock()
    store = TicketStore(ttl_seconds=5.0, clock=clock)
    store.mint()
    store.mint()
    clock.now += 10.0
    store.mint()
    assert len(store) == 1


def test_tickets_are_unguessable_and_distinct():
    store = TicketStore(max_outstanding=1000)
    minted = {store.mint() for _ in range(200)}
    assert len(minted) == 200
    assert all(len(t) >= 40 for t in minted)
