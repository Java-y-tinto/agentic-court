# Round trip of the chat persistence layer (src/ui/store.py).

from src.ui.store import ChatStore


def test_round_trip(tmp_path):
    store = ChatStore(tmp_path / "chats.db")
    store.upsert_chat("a", "First chat", "10:00")
    store.add_message("a", "user", "hello")
    store.add_message("a", "assistant", "hi there")
    store.upsert_chat("b", "Second", "10:05")
    store.upsert_chat("a", "Renamed", "10:00")  # update, not duplicate
    store.close()

    store = ChatStore(tmp_path / "chats.db")
    assert store.chats() == [("a", "Renamed", "10:00"), ("b", "Second", "10:05")]
    assert store.messages("a") == [("user", "hello"), ("assistant", "hi there")]
    assert store.messages("b") == []
    store.delete_chat("a")
    assert store.chats() == [("b", "Second", "10:05")]
    assert store.messages("a") == []
    store.close()
