"""Write the catalogue, the program list, importable bookmarks and the log as files."""
import html
import json
import os
from datetime import datetime

from .browsers import BrowserData
from .console import banner_lines
from .i18n import language, page_strings, t
from .paths import errors, write_text
from .scanner import CATEGORIES, COPIED

TEMPLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")


def _template(name):
    with open(os.path.join(TEMPLATES, name), encoding="utf-8") as f:
        return f.read()


def _for_script(data):
    """JSON that is safe inside a <script> tag, whatever the file names contain."""
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def render_page(template, title, data):
    data = dict(data, t=page_strings(), locale={"it": "it-IT", "en": "en-GB"}[language()],
                catalog=t("file_catalog"), programs=t("file_programs"), log=t("file_log"),
                created=datetime.now().strftime("%Y-%m-%d %H:%M"))
    page = _template(template)
    for mark, value in (("{{LANG}}", language()), ("{{TITLE}}", html.escape(title)),
                        ("/*STYLE*/", _template("style.css")), ("{{BANNER}}", "\n".join(banner_lines())),
                        ("/*DATA*/null", _for_script(data))):
        page = page.replace(mark, value)
    return page


def _file_rows(scanner, entries):
    for e in entries:
        row = [CATEGORIES.index(e.category), e.rel.replace("\\", "/"), e.size, e.mtime, e.status, int(e.is_folder),
               None, None, e.packages if e.status == COPIED else None]
        # Recycle bin and several partitions: the name shown is not where the file is.
        if len(scanner.roots) > 1 or os.path.join(scanner.root, e.rel) != e.src:
            row[6] = e.src.replace("\\", "/")
        if e.same_as and e.status == COPIED:  # link to the identical file that was kept
            row[6:8] = None, e.same_as.target.replace("\\", "/")
        while row[-1] is None:
            row.pop()
        yield row


def _bookmark_file(browsers):
    """The Netscape format every browser can import."""
    out = ["<!DOCTYPE NETSCAPE-Bookmark-file-1>",
           '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
           "<TITLE>Bookmarks</TITLE>", "<H1>Bookmarks</H1>", "<DL><p>"]
    for index, source in enumerate(browsers.sources):
        rows = [row for row in browsers.bookmarks if row[0] == index]
        if rows:
            out.append("<DT><H3>%s</H3>\n<DL><p>" % html.escape(source))
            out += ['<DT><A HREF="%s">%s</A>' % (html.escape(url), html.escape(title or url))
                    for _, _, title, url in rows]
            out.append("</DL><p>")
    return "\n".join(out + ["</DL><p>"])


def package_page(scanner, number, entries):
    """(name, HTML) of the page inside one package: it works without the others."""
    title = "%s %02d" % (t("package"), number)
    return title.upper() + ".html", render_page("catalog.html", title, {
        "root": ", ".join(scanner.roots).replace("\\", "/"), "windows": "", "users": [name for name, _ in scanner.users],
        "categories": [t("cat_" + c) for c in CATEGORIES], "files": list(_file_rows(scanner, entries)),
        "browsers": BrowserData().as_dict(), "notes": [], "errors": 0, "part": number})


def write_report(folder, scanner, browsers, notes, programs):
    write_text(os.path.join(folder, t("file_catalog")), render_page("catalog.html", t("p_catalog"), {
        "root": ", ".join(scanner.roots).replace("\\", "/"), "windows": programs["windows"],
        "users": [name for name, _ in scanner.users], "categories": [t("cat_" + c) for c in CATEGORIES],
        "files": list(_file_rows(scanner, scanner.entries)), "browsers": browsers.as_dict(), "notes": notes,
        "errors": len(errors), "part": 0}))
    write_text(os.path.join(folder, t("file_programs")), render_page("programs.html", t("p_programs"), dict(
        programs, installers=[[rel.replace("\\", "/"), size, date] for rel, size, date in scanner.installers])))
    if browsers.bookmarks:
        write_text(os.path.join(folder, t("file_bookmarks")), _bookmark_file(browsers))
    write_text(os.path.join(folder, t("file_log")), "\n".join([
        t("log_title", datetime.now().strftime("%Y-%m-%d %H:%M"), ", ".join(scanner.roots)), "",
        t("log_errors", len(errors)), *errors, "", t("log_skipped"), *scanner.skipped, "",
        t("log_ignored", scanner.ignored), ""]))
