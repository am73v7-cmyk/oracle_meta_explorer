#!/usr/bin/env python3

import getpass
import sys
import oracledb
from textwrap import shorten

# --- Helper DB query functions ------------------------------------------------

def safe_query(conn, sql, params=None):
    """Run a query and return rows (list of tuples) and column names."""
    cursor = conn.cursor()
    try:
        cursor.execute(sql, params or {})
        cols = [d[0] for d in cursor.description] if cursor.description else []
        rows = cursor.fetchall()
        return cols, rows
    except Exception as e:
        return ["ERROR"], [(str(e),)]
    
# --- Metadata retrieval ------------------------------------------------------

def list_objects(conn, obj_type):
    """Return a list of object names (strings) for the chosen object type."""
    obj_type = obj_type.lower()
    if obj_type == "tables":
        sql = "SELECT table_name FROM user_tables ORDER BY table_name"
    elif obj_type == "views":
        sql = "SELECT view_name FROM user_views ORDER BY view_name"
    elif obj_type == "sequences":
        sql = "SELECT sequence_name FROM user_sequences ORDER BY sequence_name"
    elif obj_type == "users":
        # Try DBA_USERS for richer info, fallback to ALL_USERS
        sql = "SELECT username FROM all_users ORDER BY username"
    else:
        return []
    cols, rows = safe_query(conn, sql)
    return [r[0] for r in rows] if rows else []

def get_table_columns(conn, table_name):
    sql = """
    SELECT column_id, column_name, data_type,
           NVL(data_length, -1) AS data_length,
           data_precision, data_scale, nullable
      FROM user_tab_columns
     WHERE table_name = :t
     ORDER BY column_id
    """
    return safe_query(conn, sql, {"t": table_name})

def get_table_constraints(conn, table_name):
    sql = """
    SELECT uc.constraint_name, uc.constraint_type, uc.status, ucc.column_name
    FROM user_constraints uc
    LEFT JOIN user_cons_columns ucc
        ON uc.constraint_name = ucc.constraint_name AND uc.table_name = ucc.table_name
    WHERE uc.table_name = :t
    ORDER BY uc.constraint_name, ucc.position
    """
    return safe_query(conn, sql, {"t": table_name})

def get_table_indexes(conn, table_name):
    sql = """
    SELECT ui.index_name, ui.uniqueness, uic.column_name, uic.column_position
    FROM user_indexes ui
    LEFT JOIN user_ind_columns uic
        ON ui.index_name = uic.index_name
    WHERE ui.table_name = :t
    ORDER BY ui.index_name, uic.column_position
    """
    return safe_query(conn, sql, {"t": table_name})

def get_view_definition(conn, view_name):
    # ALL_VIEWS may be more available for non-owner; user_views for owner
    sql = "SELECT text FROM user_views WHERE view_name = :v"
    cols, rows = safe_query(conn, sql, {"v": view_name})
    if rows and rows[0]:
        return cols, rows
    # fallback to ALL_VIEWS
    sql2 = "SELECT text FROM all_views WHERE view_name = :v"
    return safe_query(conn, sql2, {"v": view_name})

def get_sequence_info(conn, seq_name):
    sql = """
    SELECT sequence_name, min_value, max_value, increment_by, cycle_flag, order_flag, last_number
      FROM user_sequences
     WHERE sequence_name = :s
    """
    return safe_query(conn, sql, {"s": seq_name})

def get_user_info(conn, username):
    # Try DBA_USERS (requires privilege), fallback to ALL_USERS (less info)
    sql = "SELECT username, account_status, default_tablespace FROM dba_users WHERE username = :u"
    cols, rows = safe_query(conn, sql, {"u": username})
    if cols == ["ERROR"]:
        sql2 = "SELECT username FROM all_users WHERE username = :u"
        return safe_query(conn, sql2, {"u": username})
    return cols, rows

# --- UI helpers ---------------------------------------------------------------

def print_menu(title, options):
    print("\n" + title)
    print("-" * len(title))
    for i, opt in enumerate(options, start=1):
        print(f"{i}. {opt}")
    print()

def choose_number(prompt, max_n):
    while True:
        try:
            choice = input(prompt).strip()
            if choice == "":
                return None
            n = int(choice)
            if 1 <= n <= max_n:
                return n
            print(f"Enter a number between 1 and {max_n} (or blank to cancel).")
        except ValueError:
            print("Not a number. Try again.")

def pause():
    input("\nPress Enter to continue...")

# --- Main program loop -------------------------------------------------------

def main():
    print("Welcome to Oracle Metadata Explorer!")
    print("-----------------------------------")
    user = input("Enter username: ").strip()
    pwd = getpass.getpass("Enter password: ")
    host = input("Enter host (default: localhost): ").strip() or "localhost"
    port = input("Enter port (default: 1521): ").strip() or "1521"
    service = input("Enter service name (e.g. orclpdb1/orcl): ").strip()
    if not service:
        print("Service name is required. Exiting.")
        return

    dsn = f"{host}:{port}/{service}"

    try:
        # oracledb.connect will raise on failure
        conn = oracledb.connect(user=user, password=pwd, dsn=dsn)
    except Exception as e:
        print(f"Connection failed: {e}")
        return

    print("\nConnected. Current DB user:", end=" ")
    try:
        c, r = safe_query(conn, "SELECT USER FROM DUAL")
        print(r[0][0] if r else "unknown")
    except Exception:
        print("unknown")

    main_options = ["Tables", "Views", "Sequences", "Users", "Exit"]

    while True:
        print_menu("Select the object type you want to view:", main_options)
        opt = choose_number("Enter option number: ", len(main_options))
        if opt is None:
            print("No option selected. Exiting.")
            break
        selection = main_options[opt - 1]

        if selection == "Exit":
            print("Goodbye.")
            break

        objects = list_objects(conn, selection)
        if not objects:
            print(f"No {selection.lower()} found or you lack privileges to view them.")
            pause()
            continue

        print(f"\nAvailable {selection}:")
        for i, name in enumerate(objects, start=1):
            print(f"{i}. {name}")
        choice = choose_number(f"Select a {selection[:-1].lower()} number: ", len(objects))
        if choice is None:
            continue
        obj_name = objects[choice - 1]
        print(f"\nYou selected: {obj_name}")

        # Show metadata options depending on object type
        if selection == "Tables":
            table_menu = ["Columns", "Constraints", "Indexes", "Back to main menu"]
            print_menu(f"Choose what to view about {obj_name}:", table_menu)
            t_opt = choose_number("Enter option number: ", len(table_menu))
            if t_opt is None or table_menu[t_opt - 1] == "Back to main menu":
                continue
            sub = table_menu[t_opt - 1]
            if sub == "Columns":
                cols, rows = get_table_columns(conn, obj_name)
                if cols == ["ERROR"]:
                    print("Error:", rows[0][0])
                else:
                    print("\nColumns:")
                    print("-" * 40)
                    print("{:<4} {:<30} {:<15} {:<8} {:<8} {:<6}".format(
                        "ID", "NAME", "TYPE", "LEN", "PREC", "NULL"))
                    for r in rows:
                        cid, cname, dtype, dlen, dprec, dscale, nullable = r
                        print("{:<4} {:<30} {:<15} {:<8} {:<8} {:<6}".format(
                            cid, cname, dtype, dlen, dprec if dprec is not None else "", nullable))
                pause()

            elif sub == "Constraints":
                cols, rows = get_table_constraints(conn, obj_name)
                if cols == ["ERROR"]:
                    print("Error:", rows[0][0])
                else:
                    print("\nConstraints:")
                    last = None
                    for r in rows:
                        cname, ctype, status, col = r
                        if cname != last:
                            print(f"\n{cname}  [{ctype}]  status={status}")
                            print("  columns:", end=" ")
                        print(col or "", end=" ")
                        last = cname
                    print()
                pause()

            elif sub == "Indexes":
                cols, rows = get_table_indexes(conn, obj_name)
                if cols == ["ERROR"]:
                    print("Error:", rows[0][0])
                else:
                    print("\nIndexes:")
                    last = None
                    for r in rows:
                        iname, unique, col, pos = r
                        if iname != last:
                            print(f"\n{iname}  unique={unique}")
                            print("  columns:", end=" ")
                        print(col or "", end=" ")
                        last = iname
                    print()
                pause()

        elif selection == "Views":
            view_menu = ["Definition (query text)", "Columns", "Back to main menu"]
            print_menu(f"Choose what to view about {obj_name}:", view_menu)
            v_opt = choose_number("Enter option number: ", len(view_menu))
            if v_opt is None or view_menu[v_opt - 1] == "Back to main menu":
                continue
            sub = view_menu[v_opt - 1]
            if sub == "Definition (query text)":
                cols, rows = get_view_definition(conn, obj_name)
                if cols == ["ERROR"]:
                    print("Error:", rows[0][0])
                else:
                    print("\nView text (shortened if long):")
                    for r in rows:
                        text = r[0] or ""
                        print(shorten(text, width=1000, placeholder="..."))
                pause()
            elif sub == "Columns":
                cols, rows = get_table_columns(conn, obj_name)  # user_tab_columns works for views too
                if cols == ["ERROR"]:
                    print("Error:", rows[0][0])
                else:
                    print("\nColumns:")
                    for r in rows:
                        cid, cname, dtype, dlen, dprec, dscale, nullable = r
                        print(f"{cname:<30} {dtype:<15} nullable={nullable}")
                pause()

        elif selection == "Sequences":
            cols, rows = get_sequence_info(conn, obj_name)
            if cols == ["ERROR"]:
                print("Error:", rows[0][0])
            else:
                print("\nSequence info:")
                if rows:
                    for c, v in zip(cols, rows[0]):
                        print(f"{c}: {v}")
            pause()


        elif selection == "Users":
            # show info about the selected user (may be limited)
            cols, rows = get_user_info(conn, obj_name)
            if cols == ["ERROR"]:
                print("Error:", rows[0][0])
            else:
                print("\nUser info:")
                if rows:
                    # pretty print
                    for r in rows:
                        for c, v in zip(cols, r):
                            print(f"{c}: {v}")
                        print("-" * 20)
            pause()

    try:
        conn.close()
    except Exception:
        pass

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted. Bye.")
        sys.exit(0)
