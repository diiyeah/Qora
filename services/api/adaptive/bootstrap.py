"""CLI bootstrap utility for privileged QORA accounts and registration invite codes (Stage 1)."""

import argparse
from getpass import getpass
import sys
from typing import Literal, cast

from services.api.adaptive.storage import LearnerStorage


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QORA privileged auth bootstrap CLI")
    parser.add_argument(
        "--db-path",
        default=None,
        help="Optional SQLite database path (defaults to QORA_DB_PATH or data/qora.db).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    user_cmd = sub.add_parser("create-user", help="Bootstrap an admin, instructor, or researcher account")
    user_cmd.add_argument("--username", required=True)
    user_cmd.add_argument("--display-name", required=True)
    user_cmd.add_argument("--email", default=None)
    user_cmd.add_argument("--role", choices=["admin", "instructor", "researcher"], default="admin")
    user_cmd.add_argument("--password", default=None, help="Omit to enter interactively without shell history")

    invite_cmd = sub.add_parser("create-invite", help="Generate an invite code for instructor/researcher registration")
    invite_cmd.add_argument("--role", choices=["instructor", "researcher", "admin"], default="instructor")
    invite_cmd.add_argument("--uses", type=int, default=1)
    invite_cmd.add_argument("--ttl-hours", type=int, default=168)
    invite_cmd.add_argument("--created-by", default="cli_bootstrap")

    list_cmd = sub.add_parser("list-invites", help="List configured invite records")
    list_cmd.set_defaults(_noop=True)

    args = parser.parse_args(argv)
    storage = LearnerStorage(db_path=args.db_path)

    if args.command == "create-user":
        password = args.password if args.password is not None else getpass("Password: ")
        created = storage.bootstrap_privileged_user(
            username=args.username,
            password=password,
            display_name=args.display_name,
            role=cast(Literal["instructor", "researcher", "admin"], args.role),
            email=args.email,
        )
        print(f"Bootstrapped {created.role} account: username={created.username} user_id={created.user_id}")
        return 0

    if args.command == "create-invite":
        created_inv = storage.create_role_invite(
            role=cast(Literal["instructor", "researcher", "admin"], args.role),
            created_by=args.created_by,
            max_uses=args.uses,
            ttl_hours=args.ttl_hours,
        )
        print(
            f"Invite created: invite_id={created_inv.invite.invite_id} "
            f"role={created_inv.invite.role} uses={created_inv.invite.max_uses} "
            f"expires_at={created_inv.invite.expires_at}\nINVITE_CODE={created_inv.invite_code}"
        )
        return 0

    if args.command == "list-invites":
        for inv in storage.list_role_invites():
            print(
                f"{inv.invite_id} | role={inv.role} | used={inv.used_count}/{inv.max_uses} "
                f"| revoked={inv.revoked} | expires={inv.expires_at}"
            )
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
