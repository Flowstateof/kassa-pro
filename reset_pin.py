"""Admin recovery tool: reset a user's PIN directly in the local database.

Use when an Admin/Kassir PIN is forgotten or the account is locked out,
with no in-app recovery flow available. Run with the server stopped.

    python reset_pin.py "Admin" 1357
    python reset_pin.py "Aytac M." 2468
"""
import sys, sqlite3, hashlib, secrets, pathlib

def hash_pin(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 120_000).hex()

def main():
    if len(sys.argv) != 3:
        print("Usage: python reset_pin.py <user name> <new PIN (4-6 digits)>")
        sys.exit(1)
    name, pin = sys.argv[1], sys.argv[2]
    if not (pin.isdigit() and 4 <= len(pin) <= 6):
        print("PIN must be 4-6 digits")
        sys.exit(1)

    db_path = pathlib.Path(__file__).parent / "data" / "kassa.db"
    db = sqlite3.connect(db_path)
    row = db.execute("SELECT id FROM users WHERE name=?", (name,)).fetchone()
    if not row:
        names = [r[0] for r in db.execute("SELECT name FROM users")]
        print(f"No user named {name!r}. Known users: {names}")
        sys.exit(1)

    salt = secrets.token_hex(16)
    h = hash_pin(pin, salt)
    db.execute(
        "UPDATE users SET pin_hash=?, salt=?, must_change=1, failed=0, locked_until=0 WHERE id=?",
        (h, salt, row[0]),
    )
    db.commit()
    print(f"PIN reset for {name!r}. New PIN: {pin} (must be changed on next login).")

if __name__ == "__main__":
    main()
