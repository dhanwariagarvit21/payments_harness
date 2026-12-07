import re

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "dozen": 12,
    "fifteen": 15, "twenty": 20,
}


def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words}


def numbers_in(text: str) -> set[float]:
    """Every number the user actually wrote, as digits or as a number word."""
    low = text.lower().replace(",", "")
    found = {float(x) for x in re.findall(r"\d+(?:\.\d+)?", low)}
    for word, value in NUMBER_WORDS.items():
        if re.search(rf"\b{word}\b", low):
            found.add(float(value))
    if re.search(r"\b(a|an)\b", low):
        found.add(1.0)                       # "buy a laptop" means a quantity of one
    return found