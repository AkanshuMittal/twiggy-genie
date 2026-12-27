import re

_LINE = re.compile(r"^(\s*[-*]\s*\*\*)(.+?)(\*\*\s*[—–-]\s*(.+?)\s*[—–-]\s*₹\s*([\d,]+).*)$", re.S)
_SIZE = re.compile(r" \((combo|large|regular|special)\)$")
_SAYS_NO = re.compile(r"\b(no|not|none|sorry|cannot|unavailable|nahi|nahin)\b|n['’]t\b", re.I)

# Dish words that are an allergen, followed by a word that makes them a dish.
_ALLERGEN_WORDS = {
    "egg": r"egg|anda",
    "shellfish": r"prawn|shrimp|crab|lobster",
    "fish": r"fish",
    "dairy": r"paneer|cheese",
    "tree_nut": r"cashew|kaju|badam",
    "peanut": r"peanut",
}
_DISH = r"fried rice|rice|curry|biryani|masala|tikka|noodles|roll|bhurji|paratha|fry|chikki"


def _key(restaurant: str, dish: str, price: int) -> list:
    return [restaurant.strip().lower(), dish.strip(), int(price)]


def from_menu(menu: dict) -> list[list]:
    return [_key(menu["name"], d["name"], d["price"]) for d in menu["dishes"] if d["allowed"]]


def from_cart(cart: dict) -> list[list]:
    name = cart.get("restaurant_name") or ""
    return [_key(name, i["name"], i["unit_price"]) for i in cart["items"]]


def refusal(text: str, allergens: list[str], hinglish: bool) -> str:
    """Said by code when the dish asked for is itself one of the saved allergens."""
    for code, words in _ALLERGEN_WORDS.items():
        if code not in allergens:
            continue
        found = re.search(rf"\b((?:{words})s? (?:{_DISH}))\b", text.lower())
        before = text.lower()[: found.start()] if found else ""
        if found and not re.search(r"\b(no|without|not)\s+$", before):
            dish, allergen = found.group(1), code.replace("_", " ")
            return (
                f"**{dish.capitalize()}** aapke liye safe nahi hai: aapko {allergen} allergy "
                "hai, isliye main ise add nahi karunga."
                if hinglish
                else f"I cannot give you **{dish}**: you are allergic to {allergen}."
            )
    return ""


def nothing_found(reply: str, city: str, hinglish: bool) -> str:
    """For a turn whose searches all came back empty. Empty if the reply says so itself."""
    if _SAYS_NO.search(reply):
        return ""
    return (
        f"{city} mein is search se koi restaurant nahi mila."
        if hinglish
        else f"I found no restaurant matching that in {city} right now."
    )


class ReplyFilter:
    """Takes the reply as it streams. Ordinary text passes at once; a line that starts
    like a list item is held until it is complete and checked."""

    def __init__(self, seen: list[list], hinglish: bool):
        self.seen = seen
        self.hinglish = hinglish
        self.text = ""  # what was let through
        self._buffer = ""
        self._plain = False  # inside a line that already proved to be ordinary text
        self._listed: set[tuple] = set()
        self._kept = self._dropped = 0

    def feed(self, chunk: str) -> str:
        self._buffer += chunk
        out = ""
        while self._buffer:
            end = self._buffer.find("\n") + 1  # 0: the line is not complete yet
            if not self._plain:
                start = self._buffer.lstrip(" \t")[:1]
                if start in ("", "-", "*"):  # a list item, or too early to tell
                    if not end:
                        break
                    out += self._check(self._buffer[:end])
                    self._buffer = self._buffer[end:]
                    continue
                self._plain = True
            out += self._buffer[:end] if end else self._buffer
            self._buffer = self._buffer[end:] if end else ""
            self._plain = not end
        return self._pass(out)

    def finish(self) -> str:
        out = self._check(self._buffer)
        self._buffer = ""
        if self._dropped and not self._kept:
            out += (
                "\n\nMaine ye options menu mein verify nahi kiye, isliye hata diye. "
                "Cuisine ya dish batao, main search karta hoon."
                if self.hinglish
                else "\n\nI could not verify those options on a menu, so I removed them. "
                "Tell me a cuisine or dish and I will search."
            )
        return self._pass(out)

    def _pass(self, text: str) -> str:
        self.text += text
        return text

    def _check(self, line: str) -> str:
        match = _LINE.match(line)
        if not match:
            return line
        start, name, rest, place, price = match.groups()
        place, price = place.strip().lower(), int(price.replace(",", ""))
        here = [dish for where, dish, cost in self.seen if where == place and cost == price]
        exact = [dish for dish in here if dish.lower() == name.strip().lower()]
        base = _SIZE.sub("", name.strip().lower())
        close = [
            dish
            for dish in here
            if _SIZE.sub("", dish.lower()) == base and (place, dish, price) not in self._listed
        ]
        if not (exact or close):
            self._dropped += 1
            return ""
        dish = (exact or close)[0]
        self._listed.add((place, dish, price))
        self._kept += 1
        return f"{start}{dish}{rest}"