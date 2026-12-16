"""
agents/language.py
Language rules for the web chat. The agent prompts are written in English; when the
customer is using Chinese, language_rules() is added to the end of the prompt.
"""
import re

from data.loader import cat_breeds, dog_breeds

_CJK = re.compile(r"[\u4e00-\u9fff]")


def is_chinese(page_lang: str, user_text: str) -> bool:
    """Chinese if the customer typed Chinese, or the page is in Chinese and they didn't type an English sentence."""
    if _CJK.search(user_text or ""):
        return True
    # Short Latin input ("Ragdoll", "ok", an email) on the Chinese page is not a switch to English
    return page_lang == "zh" and len(re.findall(r"[A-Za-z']+", user_text or "")) < 4


def language_rules() -> str:
    names = "、".join(f"{en}={b['name_zh']}" for en, b in {**cat_breeds(), **dog_breeds()}.items())
    return (
        "\n\nLANGUAGE (overrides the example wording above): the customer is using Chinese. "
        "Reply in natural, warm Simplified Chinese, the way a friendly shop assistant in China would speak. "
        "The English sample sentences above show meaning only: say the same thing in Chinese, never copy them. "
        "Address the customer as 您. Always use these Chinese breed names: " + names + ". "
        "Call products by the name_zh returned by the tools, and call pet food 宠物食品, never 粮食. Keep the store names Downtown, Midtown and East End "
        "in English (e.g. Downtown 店). Prices are in Canadian dollars: write 900 加元. "
        "Search tools need English queries, so translate the customer's words first. "
        "ACTION TAGS are code: keep the tag name, SKUs, numbers and the words delivery / pickup exactly in English. "
        "Only the CHECKOUT <description> is written in Chinese, and it must include the Chinese breed name, "
        "e.g. [ACTION:CHECKOUT|英国短毛猫幼猫 - 蓝灰色弟弟，3个月|900|delivery]."
    )
