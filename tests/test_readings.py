"""Characters with several readings, in words pypinyin's dictionary does not list."""
import re

import pytest


@pytest.mark.parametrize("hanzi, pinyin", [
    # each reading, and beside it a phrase the same rule must leave alone
    ("重置，重要", "chóng zhì, zhòng yào"),
    ("多重攻击，有多重要，更多重担", "duō chóng gōng jī, yǒu duō zhòng yào, gèng duō zhòng dàn"),
    ("那只猫，这只是", "nà zhī māo, zhè zhǐ shì"),
    ("称之为，因为他", "chēng zhī wéi, yīn wèi tā"),
    ("用不着，看着", "yòng bù zháo, kàn zhe"),
    ("被选中，在辐射中", "bèi xuǎn zhòng, zài fú shè zhōng"),
    ("击中，袭击中，生命中", "jī zhòng, xí jī zhōng, shēng mìng zhōng"),
    ("正常地上床，躺在地上", "zhèng cháng de shàng chuáng, tǎng zài dì shàng"),
    ("看得出来，寻得宝藏，嗅觉得到", "kàn de chū lái, xún dé bǎo zàng, xiù jué dé dào"),
    ("把我当傻子，叮当", "bǎ wǒ dàng shǎ zi, dīng dāng"),
    ("运转，幸运转轮", "yùn zhuǎn, xìng yùn zhuàn lún"),
    ("我最在行，正在行军", "wǒ zuì zài háng, zhèng zài xíng jūn"),
    ("并肩同行，我的同行们", "bìng jiān tóng xíng, wǒ de tóng háng men"),
    ("长柄刀，这么长时间，队长", "cháng bǐng dāo, zhè me cháng shí jiān, duì zhǎng"),
    ("塞伦涅，塞满", "sài lún niè, sāi mǎn"),
    ("沙洛佛克，仿佛", "shā luò fó kè, fǎng fú"),
    ("塞弗勒斯，勒死", "sài fú lè sī, lēi sǐ"),
    ("吓不倒，倒是", "xià bù dǎo, dào shì"),
    ("羊皮卷，第三卷，席卷", "yáng pí juàn, dì sān juàn, xí juǎn"),
    ("原子教，教我", "yuán zǐ jiào, jiāo wǒ"),
    ("巴尔之子，男子，孩子", "bā'ěr zhī zǐ, nán zǐ, hái zi"),
    ("长着翅膀，不长脑子，时间长了", "zhǎng zhe chì bǎng, bù zhǎng nǎo zi, shí jiān cháng le"),
    ("要塞，塞牙缝", "yào sài, sāi yá fèng"),
    ("哪种植入体，种植", "nǎ zhǒng zhí rù tǐ, zhòng zhí"),
    ("太脏了，内脏", "tài zāng le, nèi zàng"),
    ("不怀好意，好奇", "bù huái hǎo yì, hào qí"),
    ("不切实际，切成两半", "bù qiè shí jì, qiē chéng liǎng bàn"),
    ("咆哮，拽，掺", "páo xiào, zhuài, chān"),
])
def test_readings(converter, hanzi, pinyin):
    result = [plain(phrase) for phrase in converter.convert(hanzi).split(",")]
    assert result == [plain(phrase) for phrase in pinyin.split(",")]


def plain(text: str) -> str:
    """Letters only, with 不 and 一 before tone changes, since test_pinyin.py checks those."""
    return re.sub(r"[ ']", "", text.lower()).replace("bú", "bù")
