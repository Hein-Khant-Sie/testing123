"""Read terminal input and handle yes/no prompts."""


class UserQuit(Exception):
    pass


def read(prompt):
    raw=input(prompt).strip()
    if raw.lower() in ("q","quit","exit","退出"):
        raise UserQuit()
    return raw


def yes_no(label,tr,default=False):
    while True:
        raw=read(tr.text("input.yesno",label=label,default="Y/n" if default else "y/N")).lower()
        if not raw:return default
        if raw in ("yes","y","1","是"):return True
        if raw in ("no","n","0","否"):return False
        print(tr.text("input.yesno_hint"))
