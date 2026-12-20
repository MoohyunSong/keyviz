"""두벌식 자판 키 -> 한글 자모, 자모 나열 -> 완성형 음절 조합."""

CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = "\0ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"

DUBEOL = dict(zip("qwertyuiopasdfghjklzxcvbnm", "ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔㅁㄴㅇㄹㅎㅗㅓㅏㅣㅋㅌㅊㅍㅠㅜㅡ"))
DUBEOL_SHIFT = {"q": "ㅃ", "w": "ㅉ", "e": "ㄸ", "r": "ㄲ", "t": "ㅆ", "o": "ㅒ", "p": "ㅖ"}

VOWEL_PAIRS = {("ㅗ", "ㅏ"): "ㅘ", ("ㅗ", "ㅐ"): "ㅙ", ("ㅗ", "ㅣ"): "ㅚ", ("ㅜ", "ㅓ"): "ㅝ",
               ("ㅜ", "ㅔ"): "ㅞ", ("ㅜ", "ㅣ"): "ㅟ", ("ㅡ", "ㅣ"): "ㅢ"}
JONG_PAIRS = {("ㄱ", "ㅅ"): "ㄳ", ("ㄴ", "ㅈ"): "ㄵ", ("ㄴ", "ㅎ"): "ㄶ", ("ㄹ", "ㄱ"): "ㄺ",
              ("ㄹ", "ㅁ"): "ㄻ", ("ㄹ", "ㅂ"): "ㄼ", ("ㄹ", "ㅅ"): "ㄽ", ("ㄹ", "ㅌ"): "ㄾ",
              ("ㄹ", "ㅍ"): "ㄿ", ("ㄹ", "ㅎ"): "ㅀ", ("ㅂ", "ㅅ"): "ㅄ"}
JONG_SPLIT = {v: k for k, v in JONG_PAIRS.items()}


def key_to_jamo(letter, shift):
    """letter: 'a'~'z'"""
    if shift and letter in DUBEOL_SHIFT:
        return DUBEOL_SHIFT[letter]
    return DUBEOL.get(letter)


def is_vowel(j):
    return j in JUNG


def _syllable(cho, jung, jong):
    if cho and jung:
        return chr(0xAC00 + (CHO.index(cho) * 21 + JUNG.index(jung)) * 28 + (JONG.index(jong) if jong else 0))
    return cho or jung or ""


def compose(jamos):
    """자모 리스트 -> [(글자, 사용한 자모 개수)]  (IME와 같은 방식으로 조합)"""
    out = []
    cho = jung = jong = None
    n = 0           # 현재 음절에 들어간 자모 수
    jong_n = 0      # 받침에 들어간 자모 수 (겹받침이면 2)

    def flush():
        nonlocal cho, jung, jong, n, jong_n
        if n:
            out.append((_syllable(cho, jung, jong), n))
        cho = jung = jong = None
        n = jong_n = 0

    for j in jamos:
        if not is_vowel(j):
            if jung and cho and not jong and j in JONG:
                jong, jong_n = j, 1
            elif jong and (jong, j) in JONG_PAIRS:
                jong, jong_n = JONG_PAIRS[(jong, j)], 2
            else:
                flush()
                cho = j
            n += 1
        else:
            if cho and not jung:
                jung = j
                n += 1
            elif jung and not jong and (jung, j) in VOWEL_PAIRS:
                jung = VOWEL_PAIRS[(jung, j)]
                n += 1
            elif jong:
                # 받침이 다음 글자의 초성으로 넘어감 (겹받침은 뒤쪽만)
                if jong in JONG_SPLIT:
                    keep, move = JONG_SPLIT[jong]
                    jong = keep
                    moved_n = 1
                else:
                    move, jong = jong, None
                    moved_n = jong_n
                n -= moved_n
                flush()
                cho, jung, n = move, j, moved_n + 1
            else:
                flush()
                jung = j
                n = 1
    flush()
    return out


if __name__ == "__main__":
    def t(keys):
        jam = [key_to_jamo(c.lower(), c.isupper()) for c in keys]
        return "".join(ch for ch, _ in compose(jam))
    for k, want in [("gksrmf", "한글"), ("dkssudgktpdy", "안녕하세요"), ("dlfrdj", "읽어"),
                    ("ghkr", "확"), ("rkqt", "값"), ("rkqtdl", "값이"), ("Tkd", "쌍"), ("rrr", "ㄱㄱㄱ"),
                    ("akdlzmfhthvmxm", "마이크로소프트"), ("dnpqm", "웹"), ("ekfrdmf", "닭을")]:
        got = t(k)
        print("OK " if got == want else "BAD", k, got, want)
