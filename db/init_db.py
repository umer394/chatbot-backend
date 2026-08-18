from db.connection import check_db_connection, init_db


def main() -> None:
    init_db()
    check_db_connection()
    print("Database tables created and connection verified.")


if __name__ == "__main__":
    main()
