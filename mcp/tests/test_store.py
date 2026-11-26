import os
import stat

import pytest

from pob2_mcp.store import BuildStore


@pytest.fixture
def store(tmp_path):
    return BuildStore(tmp_path / "builds")


def test_write_read_list(store):
    store.write("Witch Main", "<a/>")
    store.write("alt-1", "<b/>")
    assert store.read("Witch Main") == "<a/>"
    assert store.list() == ["Witch Main", "alt-1"]
    assert store.exists("alt-1")
    assert not store.exists("nope")


def test_overwrite_is_atomic_and_leaves_no_temp(store, tmp_path):
    store.write("x", "<1/>")
    store.write("x", "<2/>")
    assert store.read("x") == "<2/>"
    assert sorted(os.listdir(tmp_path / "builds")) == ["x.xml"]


@pytest.mark.parametrize("bad", ["../x", "", "a" * 65, "a/b", "x.xml", "tab\tname"])
def test_rejects_bad_names(store, bad):
    with pytest.raises(ValueError):
        store.write(bad, "<a/>")


def test_copy_refuses_overwrite(store):
    store.write("a", "<a/>")
    store.write("b", "<b/>")
    with pytest.raises(FileExistsError):
        store.copy("a", "b")
    store.copy("a", "b", overwrite=True)
    assert store.read("b") == "<a/>"
    store.copy("a", "c")
    assert store.read("c") == "<a/>"


def test_delete_missing_raises_keyerror(store):
    with pytest.raises(KeyError):
        store.delete("ghost")
    with pytest.raises(KeyError):
        store.read("ghost")
    store.write("a", "<a/>")
    store.delete("a")
    assert store.list() == []


def test_mtime_changes_on_write(store):
    store.write("a", "<a/>")
    m1 = store.mtime("a")
    store.write("a", "<b/>")
    assert store.mtime("a") != m1
