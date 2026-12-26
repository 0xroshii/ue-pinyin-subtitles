"""Hanzi -> Pinyin conversion and subtitle layout. Knows nothing about game files."""
from __future__ import annotations

import logging
import re
import unicodedata
import warnings

from readings import fix_readings

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
# Every <...> tag, {...} placeholder and $variable is copied through untouched
TAG_RE = re.compile(r"<[^<>\r\n]*>|\{[^{}\r\n]*\}|\$[A-Za-z_][A-Za-z0-9_]*")
# Tags that only style the text around them. All others (<ICON ...>, {0}) stand for a word.
STYLE_TAG_RE = re.compile(r"</|<(?:color|aspace|i|b)\b", re.IGNORECASE)
BREAK_RE = re.compile(r"(\r\n|\n|\r)")
PIECE_RE = re.compile(
    r"(?P<cjk>[\u3400-\u4dbf\u4e00-\u9fff]+)"
    r"|(?P<space>\s+)"
    r"|(?P<dots>…+|\.{2,})"
    r"|(?P<dash>[—–]+)"
    r"|(?P<word>[!-~]*[A-Za-z0-9][!-~]*)"
    r"|(?P<char>(.)\7*)"
)

CLOSERS = {
    "，": ",", "。": ".", "！": "!", "？": "?", "、": ",", "：": ":", "；": ";", "）": ")",
    "】": "]", "》": '"', "”": '"', "’": "'", "」": '"', "』": '"', "～": "~",
    ",": ",", ".": ".", "!": "!", "?": "?", ":": ":", ";": ";", ")": ")", "]": "]", "%": "%",
}
# Full-width ASCII, except the characters that would turn into tag or variable syntax
FULLWIDTH = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F) if chr(code) not in "＜＞｛｝＄"}
OPENERS = {"（": "(", "【": "[", "《": '"', "“": '"', "‘": "'", "「": '"', "『": '"',
           "(": "(", "[": "["}

# Names of people and places: kept as one word, capitalised, and never given an erhua ending
NAMES = (
    "威吉",  # Wedge
    # Hogwarts Legacy
    "霍格沃茨", "霍格莫德", "费德罗特", "阿兹卡班", "斯莱特林", "格兰芬多", "拉文克劳", "赫奇帕奇", "奥利凡德",
    "兰洛克", "卢克伍德", "塞巴斯蒂安", "奥米尼斯", "韦斯莱", "加雷斯", "菲戈", "娜娜", "帕比", "阿米特",
    "安妮", "迪科", "哈罗尔", "道尔", "捷克道尔", "潘妮", "罗德高克", "希罗纳", "斯科洛普", "伊西多拉",
    "皮皮鬼", "比科尔", "伊梅尔达", "史波拉特", "威克斯", "拉贝", "萨鲁", "欧克斯", "阿德莱德", "塞尔温",
    "辛格", "莫恩", "海伦", "海嘉缇", "理查德", "阿兰郡",
    # Final Fantasy VII Rebirth
    "克劳德", "巴雷特", "蒂法", "爱丽丝", "尤菲", "赤红", "凯特西", "希德", "文森特", "查德利", "扎克斯",
    "萨菲罗斯", "宝条", "路法斯", "路德", "伊莉娜", "雷诺", "史卡蕾特", "帕尔默", "蕾吉", "神罗",
    "米德加", "魔晄", "杰诺瓦", "陆行鸟", "莫古力", "布根哈根", "乔尼", "迪欧", "戴因", "毕格斯", "玛琳",
    "西斯妮", "琪里耶", "佛卡斯", "吉尔伽美什", "普莉希拉", "罗德娜", "季托夫", "柯奇", "索奇", "贝格",
    "艾米娜", "埃米娜", "格林葛林", "罗榭", "尼福尔", "奇美拉",
    # more from both games
    "布莱克", "冈特", "尤金妮亚", "卡桑德拉", "梅森", "诺拉", "崔德维尔", "洛可可", "佩吉特", "拉克汉姆",
    "阿波罗尼亚", "萨曼莎", "卢肯", "梅林", "比利威格", "格薇妮拉", "杰拉德", "阿勃祖", "塞特", "沃瓦道斯", "基德", "巴哈姆特")
# Whole phrases that jieba's dictionary lists as one word
NOT_WORDS = ("真是太", "我会", "我爱你", "别过来", "别怪", "那就好", "是因为", "你家", "那本书", "这趟路", "没路可走", "快给我", "谢谢你们", "祝你好运", "祝您好运", "帮大忙",
             "展开攻势", "不能自己", "是从", "光是在", "好好玩", "玩吧", "今天天气")
WORDS = ("找着", "魔杖", "魔药", "魔咒", "黑魔法", "扫帚", "猫头鹰", "魔晶石", "召唤兽", "紫角兽", "球遁鸟", "猫狸子", "隐形兽", "独角兽", "他妈", "他妈的")
VOWEL_INITIALS = set("aoeāáǎàōóǒòēéěè")
TONES = {c: t for t, row in enumerate(("āēīōūǖ", "áéíóúǘ", "ǎěǐǒǔǚ", "àèìòùǜ"), 1) for c in row}
FULL_ER = ("女儿", "孤儿", "婴儿", "胎儿", "幼儿", "少儿", "育儿", "健儿", "男儿")
DE_WORDS = ("难得", "不得", "获得", "取得", "赢得", "所得", "心得", "没得", "夺得", "应得", "求得", "不得了", "了不得")
DE2_WORDS = ("得到", "得救", "得了", "得知", "得以", "得分", "得意", "得手", "得逞", "得罪", "得出",
             "得体", "得力", "得当", "得失", "得奖")
# A lone 得 after one of these (or at the start of a clause) is děi, "must"
MUST_AFTER = set("我你您他她它咱们还也就又总都可须定许来去谁")
DEGREE_AFTER = ("很", "太", "真", "更", "这么", "那么", "像", "不", "多", "好", "挺")
PERCEIVE = ("听", "看", "找", "办", "做", "想", "见", "拿")
ORDINAL_BEFORE = set("第十〇零一二三四五六七八九")
ORDINAL_AFTER = set("十〇零二三四五六七八九月号楼")
YI_SPOKEN = set("同任每某这那下上另再哪")


# Readings pypinyin gets wrong in these games' text
PHRASES = {
    "扫帚": [["sào"], ["zhou"]], "飞天扫帚": [["fēi"], ["tiān"], ["sào"], ["zhou"]],
    "找着": [["zhǎo"], ["zháo"]], "好长": [["hǎo"], ["cháng"]], "还给": [["huán"], ["gěi"]],
    "不得了": [["bù"], ["dé"], ["liǎo"]], "了不得": [["liǎo"], ["bù"], ["dé"]],
    "受得了": [["shòu"], ["de"], ["liǎo"]], "一场": [["yī"], ["chǎng"]],
    "下一场": [["xià"], ["yī"], ["chǎng"]], "吉尔伽美什": [["jí"], ["ěr"], ["jiā"], ["měi"], ["shí"]],
}


def tone(syllable: str) -> int:
    return next((TONES[c] for c in syllable if c in TONES), 0)


class PinyinConverter:
    def __init__(self, capital_ok=lambda char: True) -> None:
        """``capital_ok`` says whether the game's font can draw a capital letter."""
        self.capital_ok = capital_ok
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # jieba's own regex strings warn on new Pythons
            import jieba
        from pypinyin import Style, lazy_pinyin, load_phrases_dict

        jieba.setLogLevel(logging.WARNING)
        load_phrases_dict(PHRASES)
        self._cutter = jieba.Tokenizer()
        self._cutter.initialize()
        for word in NAMES + WORDS:
            self._cutter.add_word(word, freq=100000)
        for word in NOT_WORDS:
            self._cutter.del_word(word)
        self._read = lambda word: lazy_pinyin(word, style=Style.TONE, v_to_u=False,
                                              errors=lambda chars: list(chars))

    def words(self, run: str) -> list[str]:
        """Pinyin words for a run of pure Hanzi."""
        tokens = list(self._cutter.cut(run, HMM=False))
        syllables = [s for token in tokens for s in self._read(token)]
        if len(syllables) != len(run):
            raise ValueError(f"syllable count mismatch in {run!r}")
        position = 0
        for number, token in enumerate(tokens):
            previous = tokens[number - 1] if number else ""
            following = tokens[number + 1] if number + 1 < len(tokens) else ""
            self._fix_particles(token, previous, following, syllables, position)
            position += len(token)
        fix_readings(run, syllables)
        original = list(syllables)
        position = 0
        out = []
        for token in tokens:
            for i, char in enumerate(token):
                if char in "一不":
                    self._sandhi(run, position + i, token, i, original, syllables)
            word = self._join(token, syllables[position:position + len(token)])
            if token in NAMES and self.capital_ok(word[0].upper()):
                word = word[0].upper() + word[1:]
            out.append(word)
            position += len(token)
        return out

    @staticmethod
    def _fix_particles(token, previous, following, syllables, at) -> None:
        if token == "得":
            must = (not previous or previous[-1] in MUST_AFTER) and not following.startswith(DEGREE_AFTER)
            syllables[at] = "děi" if must else "de"
        elif token == "得到" and previous[-1:] in PERCEIVE:
            syllables[at] = "de"  # 听得到, "can hear"
        elif token == "地" and previous and following:
            syllables[at] = "de"
        elif token == "长":
            syllables[at] = "cháng"
        elif token == "教":
            syllables[at] = "jiāo"
        elif len(token) == 2 and token[0] == "得" and token not in DE2_WORDS:
            syllables[at] = "děi"
        elif len(token) >= 2 and "得" in token[1:] and syllables[at + token.index("得", 1)] == "dé":
            place = token.index("得", 1)
            # 停得, 撑得住, 用得上: complement particle after a verb
            if token not in DE_WORDS and len(token) <= 3 and token[0] != "得":
                syllables[at + place] = "de"
        for i, char in enumerate(token):
            # 嗯 呣 噷 read as a bare nasal (ń, ḿ): not one of the 25 tone vowels
            if char == "嗯":
                syllables[at + i] = "en"
            elif not any(c in TONES or c in "aeiouü" for c in syllables[at + i]):
                plain = unicodedata.normalize("NFKD", syllables[at + i])
                syllables[at + i] = "".join(c for c in plain if not unicodedata.combining(c))

    @staticmethod
    def _sandhi(run, i, token, inside, original, syllables) -> None:
        before = run[i - 1] if i else ""
        after = run[i + 1] if i + 1 < len(run) else ""
        char = run[i]
        if before and before == after != char and before not in ORDINAL_BEFORE:
            syllables[i] = "yi" if char == "一" else "bu"  # 看一看, 是不是
        elif char == "不":
            if original[i] in ("bù", "bú"):
                syllables[i] = "bú" if after and after != "不" and tone(original[i + 1]) == 4 else "bù"
        elif original[i] in ("yī", "yí", "yì"):
            ends_word = inside == len(token) - 1 and inside > 0 and token[0] not in YI_SPOKEN
            if not after or ends_word or before in ORDINAL_BEFORE or after in ORDINAL_AFTER:
                syllables[i] = "yī"
            else:
                syllables[i] = "yí" if after == "个" or tone(original[i + 1]) == 4 else "yì"

    @staticmethod
    def _join(token: str, syllables: list[str]) -> str:
        if token == "得到" and syllables[0] == "de":
            return " ".join(syllables)
        word = ""
        for i, syllable in enumerate(syllables):
            if (token[i] == "儿" and i and i == len(token) - 1
                    and token not in NAMES and not token.endswith(FULL_ER)):
                word += "r"
            elif i and syllable[:1] in VOWEL_INITIALS:
                word += "'" + syllable
            else:
                word += syllable
        return word

    def convert(self, text: str) -> str:
        """Convert Hanzi and Chinese punctuation; tags and line breaks stay exactly as they are."""
        if not CJK_RE.search(TAG_RE.sub("", text)):
            return text
        return "".join(part if i % 2 else self._convert_line(part)
                       for i, part in enumerate(BREAK_RE.split(text)))

    def _convert_line(self, line: str) -> str:
        line = line.translate(FULLWIDTH)
        pieces: list[tuple[str, str]] = []  # (text, kind)
        last = 0
        for match in TAG_RE.finditer(line):
            pieces += self._pieces(line[last:match.start()])
            tag = match.group(0)
            kind = "word"
            if STYLE_TAG_RE.match(tag):
                kind = "tag_end" if tag.startswith("</") else "tag_start"
            pieces.append((tag, kind))
            last = match.end()
        pieces += self._pieces(line[last:])

        out = ""
        waiting: list[tuple[str, str]] = []  # style tags since the last visible piece
        glue = True
        for text, kind in pieces:
            if kind.startswith("tag"):
                waiting.append((text, kind))
                continue
            if kind == "dots":
                kind = "open" if glue else "close"  # leading "..." belongs to the next word
            ends = 0
            while ends < len(waiting) and waiting[ends][1] == "tag_end":
                ends += 1
            out += "".join(t for t, _ in waiting[:ends])
            if not glue and kind != "close":
                out += " "
            out += "".join(t for t, _ in waiting[ends:]) + text
            waiting = []
            glue = kind == "open"
        return out + "".join(t for t, _ in waiting)

    def _pieces(self, text: str) -> list[tuple[str, str]]:
        pieces: list[tuple[str, str]] = []
        for match in PIECE_RE.finditer(text):
            kind, value = match.lastgroup, match.group(0)
            if kind == "cjk":
                pieces += [(word, "word") for word in self.words(value)]
            elif kind == "dots":
                pieces.append(("...", "dots"))
            elif kind == "dash":
                pieces.append(("-", "word"))
            elif kind == "word":
                pieces.append((value, "word"))
            elif kind == "char":
                if value[0] in CLOSERS:
                    pieces.append((CLOSERS[value[0]] * len(value), "close"))
                elif value[0] in OPENERS:
                    pieces.append((OPENERS[value[0]] * len(value), "open"))
                elif value[0] not in "·‧・":
                    pieces.append((value, "word"))
        return pieces


def tags(text: str) -> list[str]:
    return TAG_RE.findall(text)


def wrap(text: str, width, limit: float, newline: str = "\r\n") -> str:
    """Break lines wider than ``limit`` at spaces, into lines of similar length.

    Existing line breaks are kept, and a break never falls inside a tag.
    """
    parts = BREAK_RE.split(text)
    newline = next((p for p in parts[1::2]), newline)

    def measure(line: str) -> float:
        return width(TAG_RE.sub("", line))

    def fill(words: list[str], room: float) -> list[str]:
        lines = [words[0]]
        for word in words[1:]:
            if measure(lines[-1] + " " + word) <= room:
                lines[-1] += " " + word
            else:
                lines.append(word)
        return lines

    for i in range(0, len(parts), 2):
        if measure(parts[i]) <= limit:
            continue
        kept: list[str] = []
        words = TAG_RE.sub(lambda m: kept.append(m.group(0)) or f"\ue000{len(kept) - 1}\ue001",
                           parts[i]).split(" ")
        words = [re.sub("\ue000(\\d+)\ue001", lambda m: kept[int(m.group(1))], w) for w in words]
        lines = fill(words, limit)
        room = limit
        while room > limit / 2:  # shrink until another line would be needed
            narrower = fill(words, room - 0.5)
            if len(narrower) > len(lines) or max(map(measure, narrower)) > limit:
                break
            lines, room = narrower, room - 0.5
        parts[i] = newline.join(lines)
    return "".join(parts)


def stack(mode: str, hanzi: str, pinyin: str, english: str, newline: str = "\n") -> str:
    if not english.strip() or english == hanzi:
        english = ""
    rows = {"1": (pinyin, english), "2": (hanzi, pinyin, english), "3": (hanzi, pinyin)}[mode]
    return newline.join(row for row in rows if row)


def expected_tags(mode: str, hanzi: str, english: str) -> list[str]:
    """The tags that ``stack`` must contain, in order."""
    zh, en = tags(hanzi), tags(english)
    if not english.strip() or english == hanzi:
        en = []
    return {"1": zh + en, "2": zh + zh + en, "3": zh + zh}[mode]
