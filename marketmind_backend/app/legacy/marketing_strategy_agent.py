import json


def create_marketing_strategy(product_name, product_type, product_description, country, platform, goal, budget):
    goal = goal.strip().lower()
    platform = platform.strip().lower()

    if goal not in ["sales", "brand awareness", "engagement"]:
        return {"error": "Invalid campaign goal"}
    if platform not in ["facebook", "instagram", "x", "tiktok"]:
        return {"error": "Choose Facebook, Instagram, X, or TikTok"}
    if budget <= 0:
        return {"error": "Budget must be greater than zero"}
    if not product_name.strip():
        return {"error": "Product name cannot be empty"}
    if not product_type.strip() or not product_description.strip():
        return {"error": "Product type and description are required"}
    if not country.strip():
        return {"error": "Country cannot be empty"}

    if goal == "sales":
        audience = "Potential buyers"
        content = ["Product Benefits", "Customer Reviews", "Special Offers"]
        kpis = ["Sales", "Conversions", "Click Through Rate"]
        duration = 30
    elif goal == "brand awareness":
        audience = "People interested in the product"
        content = ["Product Introduction", "Educational Posts", "Short Videos"]
        kpis = ["Reach", "Impressions", "Engagement Rate"]
        duration = 30
    else:
        audience = "Active social media users"
        content = ["Questions", "Polls", "Interactive Posts"]
        kpis = ["Likes", "Comments", "Shares"]
        duration = 14

    if platform == "instagram":
        formats = ["Reels", "Stories", "Image Posts"]
    elif platform == "facebook":
        formats = ["Facebook Posts", "Videos", "Stories"]
    elif platform == "tiktok":
        formats = ["Photo Posts", "Photo Carousels"]
    else:
        formats = ["Text Posts", "Threads", "Short Videos"]

    return {
        "product": product_name,
        "product_type": product_type,
        "description": product_description,
        "country": country,
        "platform": platform,
        "goal": goal,
        "budget": budget,
        "target_audience": audience,
        "content_types": content,
        "platform_formats": formats,
        "KPIs": kpis,
        "campaign_duration_days": duration,
        "budget_allocation": {
            "Content Creation": round(budget * 0.30, 2),
            "Paid Advertising": round(budget * 0.50, 2),
            "Testing and Optimization": round(budget * 0.20, 2)
        }
    }


def validate_campaign_inputs(product_name, product_type, product_description, country, platform, goal, budget):
    if not product_name.strip():
        return "Product name cannot be empty."
    if not product_type.strip():
        return "Product type cannot be empty."
    if not product_description.strip():
        return "Product description cannot be empty."
    if not country.strip():
        return "Country cannot be empty."
    if platform.strip().lower() not in ["facebook", "instagram", "x", "tiktok"]:
        return "Choose Facebook, Instagram, X, or TikTok."
    if goal.strip().lower() not in ["sales", "brand awareness", "engagement"]:
        return "Choose Sales, Brand Awareness, or Engagement."
    if budget <= 0:
        return "Budget must be greater than zero."
    return None


def create_campaign_timeline(campaign):
    platform = campaign["platform"]
    goal = campaign["goal"]
    duration = campaign["campaign_duration_days"]

    if platform == "instagram":
        formats = ["Reel", "Story", "Image Post"]
    elif platform == "facebook":
        formats = ["Facebook Post", "Video", "Story"]
    elif platform == "tiktok":
        formats = ["Photo Post", "Photo Carousel"]
    else:
        formats = ["Text Post", "Thread", "Short Video"]

    if goal == "sales":
        topics = ["Introduce the product", "Explain product benefits",
                  "Share customer reviews", "Publish a special offer"]
    elif goal == "brand awareness":
        topics = ["Introduce the brand", "Share educational content",
                  "Publish a product video", "Share brand highlights"]
    else:
        topics = ["Ask the audience a question", "Publish a poll",
                  "Share an interactive post", "Encourage audience comments"]

    timeline = []
    for week in range(1, (duration // 7) + 1):
        index = (week - 1) % len(topics)
        timeline.append({
            "week": week,
            "content_topic": topics[index],
            "content_format": formats[(week - 1) % len(formats)],
            "goal": goal
        })
    return timeline


def main():
    print("MARKETMIND AI - MARKETING STRATEGY AGENT")
    product_name = input("Product name: ")
    product_type = input("Product type: ")
    product_description = input("Product description: ")
    country = input("Target country: ")
    platform = input("Platform (Facebook / Instagram / X): ")
    goal = input("Goal (Sales / Brand Awareness / Engagement): ")

    try:
        budget = float(input("Campaign budget: "))
    except ValueError:
        print("Error: Budget must be a valid number.")
        return

    error = validate_campaign_inputs(
        product_name, product_type, product_description, country,
        platform, goal, budget
    )
    if error:
        print("Error:", error)
        return

    campaign = create_marketing_strategy(
        product_name, product_type, product_description, country,
        platform, goal, budget
    )
    report = {
        "project": "MarketMind AI",
        "agent": "Marketing Strategy Agent",
        "marketing_strategy": campaign,
        "campaign_timeline": create_campaign_timeline(campaign)
    }

    print("\nMARKETING STRATEGY REPORT")
    print(json.dumps(report, indent=4, ensure_ascii=False))

    with open("marketing_campaign_report.json", "w", encoding="utf-8") as file:
        json.dump(report, file, indent=4, ensure_ascii=False)

    print("\nSaved report to marketing_campaign_report.json")


if __name__ == "__main__":
    main()
