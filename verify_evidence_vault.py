"""Verify integrity of the local Sports Machine Evidence Vault."""

from evidence_vault import connect, verify_chain


def main():
    connection = connect()
    try:
        result = verify_chain(connection)
    finally:
        connection.close()
    if result["valid"]:
        print(f"Evidence Vault integrity OK: {result['verified_records']} records verified.")
        return 0
    print(f"Evidence Vault integrity FAILED at record {result['failed_id']}.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
