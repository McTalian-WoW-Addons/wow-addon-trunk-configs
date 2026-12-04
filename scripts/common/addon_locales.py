"""Discovery of addon locale directories, shared by the locale scripts."""

import glob
import os


def discover_addon_locale_dirs(locale_xml):
    """Return the locale dirs of a repo holding several addons, else [].

    An addon folder is a top-level <Name>/ holding <Name>/<Name>.toc. Unless at
    least two of them have both locale/enUS.lua and locale/<locale_xml>, return
    [] so that single-addon repos keep using the caller's single-directory
    detection.

    Once there are at least two, addon folders that have locale/enUS.lua but no
    locale/<locale_xml> are returned too, so that they fail instead of being
    skipped silently.
    """
    locale_dirs = [
        os.path.join(name, "locale")
        for name in sorted(glob.glob("*"))
        if os.path.isfile(os.path.join(name, f"{name}.toc"))
        and os.path.isfile(os.path.join(name, "locale", "enUS.lua"))
    ]
    complete = [d for d in locale_dirs if os.path.isfile(os.path.join(d, locale_xml))]
    return locale_dirs if len(complete) >= 2 else []
