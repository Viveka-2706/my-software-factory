"""ui.py - small helpers that keep the screen of every program clear and tidy.
Plain text only: no boxes, and text is never cut. Standard library only.
This file is provided by the software factory: please do not change it."""
import textwrap

TEXT_WIDTH = 78   # long sentences are wrapped to this width, so words are never cut


# ---------- headings and messages ----------
def banner(title, subtitle=""):
    """The program title, shown once when the program starts."""
    print()
    print(title)
    print("=" * len(title))
    if subtitle:
        print(subtitle)


def section(title):
    """A heading with an underline, with an empty line before it."""
    print()
    print(title)
    print("-" * len(title))


def ok(message):
    print(f"[OK]    {message}")


def error(message):
    print(f"[ERROR] {message}")


def info(message):
    print(f"[INFO]  {message}")


def pause():
    input("\nPress Enter to continue...")


def goodbye():
    print("\nGoodbye!\n")


# ---------- asking the user ----------
def menu(title, options):
    """Show a numbered menu and return the number the user chose (1 to len(options))."""
    section(title)
    for number, text in enumerate(options, 1):
        print(f"  {number}. {text}")
    while True:
        choice = input("\nChoose an option: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            print()
            return int(choice)
        error(f"Please type a number from 1 to {len(options)}.")


def ask(label, default=None):
    """Ask for one text value. Asks again if the answer is empty (unless there is a default)."""
    while True:
        hint = f" [{default}]" if default is not None else ""
        value = input(f"{label}{hint}: ").strip()
        if value:
            return value
        if default is not None:
            return str(default)
        error("This cannot be empty.")


def _range_text(minimum, maximum):
    if minimum is not None and maximum is not None:
        return f" from {minimum} to {maximum}"
    if minimum is not None:
        return f" of at least {minimum}"
    if maximum is not None:
        return f" of at most {maximum}"
    return ""


def _ask_number(label, kind, minimum, maximum):
    while True:
        text = ask(label)
        try:
            value = kind(text)
        except ValueError:
            error("Please type a whole number." if kind is int else "Please type a number.")
            continue
        if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
            error(f"Please type a number{_range_text(minimum, maximum)}.")
            continue
        return value


def ask_int(label, minimum=None, maximum=None):
    """Ask for a whole number. Asks again until it is valid."""
    return _ask_number(label, int, minimum, maximum)


def ask_float(label, minimum=None, maximum=None):
    """Ask for a number (decimals allowed). Asks again until it is valid."""
    return _ask_number(label, float, minimum, maximum)


# ---------- showing results ----------
def numbered(title, items):
    """A numbered list, one item per line. Long text is wrapped under the number, never cut.
    Use it for tips, advice, steps, history lines and other sentences."""
    section(title)
    if not items:
        info("Nothing to show yet.")
        return
    for number, text in enumerate(items, 1):
        prefix = f"  {number}. "
        print(textwrap.fill(str(text), width=TEXT_WIDTH, initial_indent=prefix,
                            subsequent_indent=" " * len(prefix)))


def table(headers, rows):
    """Columns with spaces between them and a line under the header. No boxes, nothing is cut.
    Use it for lists with several short columns, for example book, author and status."""
    if not rows:
        info("Nothing to show yet.")
        return
    rows = [["" if c is None else str(c) for c in row] for row in rows]
    headers = [str(h) for h in headers]
    widths = [max(len(headers[i]), *(len(row[i]) for row in rows)) for i in range(len(headers))]

    def line(cells):
        return ("  " + "   ".join(c.ljust(w) for c, w in zip(cells, widths))).rstrip()

    print(line(headers))
    print(line(["-" * w for w in widths]))
    for row in rows:
        print(line(row))


def report(title, items):
    """Print 'label : value' lines with the colons lined up. items is a list of (label, value) pairs."""
    section(title)
    width = max(len(str(label)) for label, _ in items)
    for label, value in items:
        print(f"  {str(label).ljust(width)} : {value}")


# ---------- running the program ----------
def run(main_function):
    """Run main_function(). Ctrl+C or Ctrl+Z ends the program quietly instead of showing an error."""
    try:
        main_function()
    except (KeyboardInterrupt, EOFError):
        goodbye()
