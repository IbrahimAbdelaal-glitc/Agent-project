"""Team module: campaign_analytics_final.py, exported verbatim from Campaign Analytics&Kpis.ipynb."""


def validate_post(post):
    required_fields = [
        "post_id", "likes", "comments", "shares",
        "reach", "impressions", "clicks", "conversions"
    ]

    for field in required_fields:
        if field not in post:
            raise ValueError(f"Missing field: {field}")

    numeric_fields = [
        "likes", "comments", "shares", "reach",
        "impressions", "clicks", "conversions"
    ]

    for field in numeric_fields:
        value = post[field]

        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{field} must be a number")

        if value < 0:
            raise ValueError(f"{field} cannot be negative")

    return True


def validate_posts(posts):
    if not isinstance(posts, list):
        raise ValueError("Posts must be a list")

    for i, post in enumerate(posts, start=1):
        try:
            validate_post(post)
        except (ValueError, TypeError) as error:
            raise ValueError(f"Post {i}: {error}")

    return True


def calculate_kpis(post):
    likes = post["likes"]
    comments = post["comments"]
    shares = post["shares"]

    reach = post["reach"]
    impressions = post["impressions"]
    clicks = post["clicks"]
    conversions = post["conversions"]

    total_engagement = likes + comments + shares

    engagement_rate = total_engagement / reach * 100 if reach > 0 else 0
    ctr = clicks / impressions * 100 if impressions > 0 else 0
    conversion_rate = conversions / clicks * 100 if clicks > 0 else 0
    frequency = impressions / reach if reach > 0 else 0

    return {
        "post_id": post["post_id"],
        "total_engagement": total_engagement,
        "engagement_rate": round(engagement_rate, 2),
        "ctr": round(ctr, 2),
        "conversion_rate": round(conversion_rate, 2),
        "frequency": round(frequency, 2)
    }


def evaluate_campaign_performance(engagement_rate):
    if engagement_rate >= 10:
        return "Good Performance"
    elif engagement_rate >= 5:
        return "Average Performance"
    else:
        return "Poor Performance"


def analyze_campaign(posts):
    validate_posts(posts)

    results = [calculate_kpis(post) for post in posts]

    total_engagement = sum(p["total_engagement"] for p in results)
    total_reach = sum(p["reach"] for p in posts)
    total_clicks = sum(p["clicks"] for p in posts)
    total_conversions = sum(p["conversions"] for p in posts)
    total_impressions = sum(p["impressions"] for p in posts)

    engagement_rate = (
        total_engagement / total_reach * 100 if total_reach > 0 else 0
    )

    ctr = total_clicks / total_impressions * 100 if total_impressions > 0 else 0
    conversion_rate = total_conversions / total_clicks * 100 if total_clicks > 0 else 0
    frequency = total_impressions / total_reach if total_reach > 0 else 0

    best_post = max(results, key=lambda p: p["conversion_rate"], default=None)
    worst_post = min(results, key=lambda p: p["conversion_rate"], default=None)

    return {
        "total_posts": len(posts),
        "total_engagement": total_engagement,
        "total_reach": total_reach,
        "total_clicks": total_clicks,
        "total_conversions": total_conversions,
        "campaign_engagement_rate": round(engagement_rate, 2),
        "campaign_ctr": round(ctr, 2),
        "campaign_conversion_rate": round(conversion_rate, 2),
        "average_frequency": round(frequency, 2),
        "performance_status": evaluate_campaign_performance(engagement_rate),
        "best_post": best_post,
        "worst_post": worst_post,
        "post_results": results
    }


def generate_insights(report):
    insights = []

    best_post = report["best_post"]
    worst_post = report["worst_post"]

    if best_post and worst_post:
        insights.append(
            f"Post {best_post['post_id']} achieved the highest "
            f"conversion rate ({best_post['conversion_rate']}%)."
        )

        insights.append(
            f"Post {worst_post['post_id']} achieved the lowest "
            f"conversion rate ({worst_post['conversion_rate']}%)."
        )

        insights.append(
            "Recommendation: Study the content and design of the "
            "best-performing post and test a similar approach."
        )

        insights.append(
            "Recommendation: Review the content and call-to-action "
            "of the lowest-performing post."
        )

    insights.append(
        f"Campaign engagement rate: {report['campaign_engagement_rate']}%."
    )
    insights.append(f"Campaign CTR: {report['campaign_ctr']}%.")
    insights.append(
        f"Campaign conversion rate: {report['campaign_conversion_rate']}%."
    )

    return insights