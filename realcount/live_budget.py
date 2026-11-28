"""Canonical owner paths, process lock and pre-authentication spend reservations."""

from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import os
from pathlib import Path
import sqlite3
import stat
from uuid import uuid4

from .x_api import LiveError, user_id


def units(value):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or not 0 < amount <= 1_000_000 or amount.as_tuple().exponent < -6:
            raise ValueError
        return int(amount * 1_000_000)
    except (ValueError, InvalidOperation, TypeError):
        raise LiveError("Use a positive dollar ceiling with at most six decimal places.") from None


def dollars(amount):
    return format(Decimal(amount) / 1_000_000, ".6f")


@dataclass(frozen=True)
class Limits:
    cap_usd: str
    page_size: int
    max_pages: int
    block_usd: str | None = None
    unblock_usd: str | None = None

    def __post_init__(self):
        units(self.cap_usd)
        if (type(self.page_size) is not int or not 1 <= self.page_size <= 1000
                or type(self.max_pages) is not int or not 1 <= self.max_pages <= 1000):
            raise LiveError("Page size and maximum pages per list must each be 1 to 1000.")
        for value in (self.block_usd, self.unblock_usd):
            if value is not None:
                units(value)

    def page_cost(self, kind):
        return self.page_size * (1000 if kind == "blocking" else 10000)

    def envelope(self):
        # Includes a second pair of identity checks, a full block-list read and a cleanup retry.
        return (units(self.block_usd) + 2 * units(self.unblock_usd)
                + 20000 + self.max_pages * self.page_cost("blocking"))


def estimate(followers, page_size, max_pages):
    limits = Limits("1", page_size, max_pages)
    if type(followers) is not int or not 0 <= followers <= 10**10:
        raise LiveError("Supply a nonnegative follower count up to 10 billion.")
    return {"followers": followers, "follower_resource_estimate_usd": dollars(followers * 10000),
            "minimum_follower_pages": (followers + page_size - 1) // page_size,
            "maximum_pages_per_list": max_pages, "maximum_resources_per_list": page_size * max_pages,
            "identity_usd": dollars(10000),
            "list_ceilings_usd": {k: dollars(limits.page_cost(k) * max_pages)
                                  for k in ("followers", "following", "blocking")},
            "ingest_ceiling_usd": dollars(10000 + page_size * max_pages * 21000),
            "pricing": "Standard read categories. No ownership discount. Verify rates in your X console."}


def _safe(path):
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        redirected = stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
        if redirected or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1):
            raise LiveError("Live storage refuses redirected or hard-linked paths.")
        if part != path and not stat.S_ISDIR(info.st_mode):
            raise LiveError("Invalid live storage directory.")


def _account_home():
    if os.name == "nt":
        import ctypes
        # CSIDL_PROFILE looks up the current process user's registered profile.
        result = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x28, None, 0, result):
            raise LiveError("Cannot locate the current user's registered profile.")
        return Path(result.value)
    import pwd
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


class OwnerFiles:
    def __init__(self, owner, root=None):
        base = _account_home() / ".realcount" if root is None else Path(root)
        if not base.is_absolute() or ".." in base.parts:
            raise LiveError("Invalid live storage root.")
        self.directory = base / "data" / "live"
        owner = user_id(owner)
        self.store = self.directory / (owner + ".rl")
        self.lock = self.directory / (owner + ".lock")
        self.money = self.directory / (owner + ".sqlite")

    def check(self):
        for path in (self.directory, self.store, self.lock, self.money,
                     *(Path(str(self.money) + suffix) for suffix in ("-journal", "-wal", "-shm"))):
            _safe(path)
            if path != self.directory and path.exists() and not path.is_file():
                raise LiveError("Expected a regular live owner file.")

    @contextmanager
    def locked(self):
        self.check()
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.check()
        with self.lock.open("a+b") as handle:
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise LiveError("Another operation holds this owner's lock.") from None
            self.check()
            yield


class Budget:
    """The same owner lock covers SQLite commits, Relate commits and request dispatch."""
    def __init__(self, files, *, read_only=False):
        if files.store.exists() and not files.money.exists():
            raise LiveError("The owner reservation ledger is missing.")
        self.db = (sqlite3.connect(files.money.as_uri() + "?mode=ro", uri=True)
                   if read_only else sqlite3.connect(files.money))
        try:
            with self.db:
                if not read_only:
                    self.db.execute("CREATE TABLE IF NOT EXISTS ledger (id TEXT, path TEXT, spent INTEGER, "
                                    "halt TEXT, until INTEGER, bound INTEGER)")
                    self.db.execute("CREATE TABLE IF NOT EXISTS hold (decision TEXT PRIMARY KEY, amount INTEGER)")
                rows = self.db.execute("SELECT id,path,bound FROM ledger").fetchall()
                if not rows:
                    if files.store.exists() or read_only:
                        raise LiveError("Unidentified owner reservation ledger.")
                    self.db.execute("INSERT INTO ledger VALUES (?,?,0,'',0,0)",
                                    (uuid4().hex, str(files.store)))
                    rows = self.db.execute("SELECT id,path,bound FROM ledger").fetchall()
                if len(rows) != 1 or rows[0][1] != str(files.store) or (rows[0][2] and not files.store.exists()):
                    raise LiveError("Owner ledger binding does not match this store.")
                self.store_id = rows[0][0]
        except BaseException:
            self.db.close()
            raise

    def status(self):
        spent, halt, until = self.db.execute("SELECT spent,halt,until FROM ledger").fetchone()
        held = self.db.execute("SELECT COALESCE(SUM(amount),0) FROM hold").fetchone()[0]
        return self.amounts(spent, held, halt, until)

    @staticmethod
    def amounts(spent=0, held=0, halt="", until=0):
        return {"reserved_usd": dollars(spent + held), "requests_reserved_usd": dollars(spent),
                "cleanup_held_usd": dollars(held), "halt": halt, "resume_after": until}

    def _reserve(self, cap, amount, decision=None, *, hold=False):
        with self.db:
            spent, held = self.db.execute("SELECT spent,(SELECT COALESCE(SUM(amount),0) FROM hold) "
                                          "FROM ledger").fetchone()
            row = self.db.execute("SELECT amount FROM hold WHERE decision=?", (decision,)).fetchone()
            own = row[0] if row else 0
            if spent + held + max(0, amount - own) > units(cap):
                raise LiveError("Owner budget exhausted before request. Check status and your dollar cap.")
            if hold:
                self.db.execute("INSERT OR REPLACE INTO hold VALUES (?,?)", (decision, max(own, amount)))
            else:
                self.db.execute("UPDATE ledger SET spent=spent+?", (amount,))
                if row:
                    self.db.execute("UPDATE hold SET amount=? WHERE decision=?", (max(0, own - amount), decision))

    def charge(self, limits, cost, decision=None):
        self._reserve(limits.cap_usd, cost, decision)

    def reserve_pair(self, limits, decision):
        self._reserve(limits.cap_usd, limits.envelope(), decision, hold=True)

    def release(self, decision):
        with self.db:
            self.db.execute("DELETE FROM hold WHERE decision=?", (decision,))

    def release_unused(self, active):
        # A crash can separate a terminal graph commit from releasing its unused allowance.
        # No other dispatcher can still own a reservation while the caller holds the owner lock.
        with self.db:
            held = self.db.execute("SELECT decision FROM hold").fetchall()
            self.db.executemany("DELETE FROM hold WHERE decision=?", (row for row in held if row[0] not in active))

    def bind(self):
        with self.db:
            self.db.execute("UPDATE ledger SET bound=1")

    def hold_access(self, message, until):
        with self.db:
            self.db.execute("UPDATE ledger SET halt=?, until=?", (message, until))

    def check_access(self, now, resume):
        status = self.status()
        if status["halt"]:
            if not resume or now < status["resume_after"]:
                raise LiveError("Provider access halted. Inspect status and explicitly resume after cooldown.")
            self.hold_access("", 0)
