"""Content generation, extracted from the team's Marketmind_AI_Content_Generation.ipynb.

Kept from the notebook:
  * the template functions (generate_caption, generate_hashtags,
    generate_caption_variations): the deterministic fallback;
  * the generate_ai_content() prompt, including its language rules and the rule
    not to invent reviews, specifications, discounts or claims.

Changed for production use:
  * the model call goes through app.services.llm (any provider, or none)
    instead of a Colab-loaded Qwen model;
  * templates were added for the content types the strategy agent produces
    but the notebook did not cover (marked below);
  * every result records how it was produced (generated_by).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from .llm import LLMError, LLMProvider

log = logging.getLogger(__name__)

# ---------- notebook prompt (unchanged wording) ----------

def build_prompt(product: str, description: str, platform: str, audience: str, content_type: str,
                 marketing_goal: str, language: str = "English", tone: str = "Persuasive") -> str:
    return f"""
You are a professional AI marketing content creator.

Product: {product}
Description: {description}
Platform: {platform}
Target Audience: {audience}
Content Type: {content_type}
Marketing Goal: {marketing_goal}
Language: {language}
Tone: {tone}

IMPORTANT LANGUAGE RULES:
- Write the entire output ONLY in {language}.
- Do not use Chinese or any other language.
- Do not mix languages.
- Use clear and natural {language}.

CONTENT RULES:
1. Generate original, engaging marketing content.
2. Make content creative and relevant to the product.
3. Adapt the content to the selected platform.
4. Include a strong call to action when appropriate.
5. Do not invent customer reviews, product specifications,
   discounts, or claims that were not provided.
6. Follow the requested content type.
7. Return only the generated marketing content.
"""


# ---------- notebook templates ----------

def generate_caption(product_data: dict[str, str], content_type: str) -> str:
    product = product_data["product"]
    description = product_data["description"].rstrip(".")
    audience = product_data["target_audience"]

    if content_type == "Product Benefits":
        return f"Discover {product}! {description}. Designed for {audience}. Get yours today!"
    if content_type == "Customer Reviews":
        return (f"Looking for the perfect {product}? Discover what makes it special! "
                f"Experience the difference today.")
    if content_type == "Special Offers":
        return f"Special offer on {product}! Don't miss your chance. Shop now!"
    # --- added: content types produced by marketing_strategy_agent.py ---
    if content_type == "Product Introduction":
        return f"Meet {product}. {description}. Made for {audience}."
    if content_type == "Educational Posts":
        return f"Did you know? {description}. Here is how {product} fits into your day."
    if content_type == "Short Videos":
        return f"Watch {product} in action: {description}."
    if content_type == "Questions":
        return f"Quick question for {audience}: what matters most to you when choosing a {product}?"
    if content_type == "Polls":
        return f"Poll time! Which would you pick first with {product}? Vote in the comments."
    if content_type == "Interactive Posts":
        return f"Tag a friend who needs {product}! {description}."
    return f"Discover {product} today! {description}"


def generate_hashtags(product_data: dict[str, str], content_type: str = "") -> list[str]:
    tags = [
        "#" + re.sub(r"[^A-Za-z0-9]", "", product_data["product"]),
        "#" + re.sub(r"[^A-Za-z0-9]", "", content_type) if content_type else "#ProductBenefits",
        "#" + re.sub(r"[^A-Za-z0-9]", "", product_data.get("country", "")),
        "#" + re.sub(r"[^A-Za-z0-9]", "", product_data["platform"]),
    ]
    if product_data.get("marketing_goal", "").lower() == "sales":
        tags[1:1] = ["#ShopNow", "#OnlineShopping"]
    seen, out = set(), []
    for t in tags:
        if len(t) > 1 and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out


def generate_caption_variations(product_data: dict[str, str]) -> list[str]:
    product = product_data["product"]
    description = product_data["description"].rstrip(".")
    return [
        f"Discover {product}! {description}. Shop now!",
        f"Your next favorite product is here! Try {product} today.",
        f"Upgrade your experience with {product}. Order yours today!",
    ]


CTA_BY_GOAL = {
    "sales": "Shop now",
    "brand awareness": "Learn more",
    "engagement": "Tell us in the comments",
}


def _clean_llm_caption(text: str) -> str:
    text = text.strip().strip('"').strip()
    return text[:2000]


def generate_post(product_data: dict[str, str], content_type: str, llm: LLMProvider, *,
                  tone: str = "Persuasive", language: str = "English", variations: int = 2) -> dict[str, Any]:
    """One post's caption, hashtags, CTA and variations, using the LLM when available."""
    goal = product_data.get("marketing_goal", "engagement")
    cta = CTA_BY_GOAL.get(goal.lower(), "Learn more")
    hashtags = generate_hashtags(product_data, content_type)
    template_variations = generate_caption_variations(product_data)

    try:
        prompt = build_prompt(product_data["product"], product_data["description"], product_data["platform"],
                              product_data["target_audience"], content_type, goal, language, tone)
        result = llm.generate(prompt, max_tokens=200)
        caption = _clean_llm_caption(result.text)
        generated_by = f"llm:{result.provider}/{result.model}"
        extra = []
        for _ in range(max(0, variations - 1)):
            try:
                extra.append(_clean_llm_caption(llm.generate(prompt, max_tokens=200).text))
            except LLMError:
                break
        var_list = extra or template_variations[: max(0, variations - 1)]
    except LLMError as exc:
        log.info("Content via templates (%s)", exc)
        caption = generate_caption(product_data, content_type)
        if cta.lower() not in caption.lower():
            caption = f"{caption} {cta}."
        generated_by = "template"
        var_list = template_variations[: max(0, variations - 1)]

    return {
        "caption": caption,
        "hashtags": hashtags,
        "cta": cta,
        "variations": var_list,
        "generated_by": generated_by,
    }
