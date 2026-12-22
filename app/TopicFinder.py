
# topic_finder.py

import json

from google.genai import types
from pydantic import BaseModel, Field

from app.ai_validation import Points, Text, generate_validated, reject_duplicates
from app.settings import get_gemini_client, get_gemini_model


# --------------------------------------------------
# 1. OUTPUT SCHEMA
# --------------------------------------------------

class TopicApproach(BaseModel):
    target_audience: Text
    writing_style: Text
    tone: Text
    suggested_headings: Points
    key_points: Points


class TopicBrief(BaseModel):
    topic: Text = Field(description="The proposed blog topic.")
    suggested_title: Text = Field(description="An engaging SEO-friendly blog title.")
    category: Text
    topic_description: Text

    why_write: Points = Field(
        description="Reasons why this topic deserves a blog."
    )

    what_to_cover: Points = Field(
        description="Important concepts and information the blog should cover."
    )

    how_to_write: TopicApproach

    target_keywords: Points
    difficulty: Text


# --------------------------------------------------
# 2. AGENT INSTRUCTIONS
# --------------------------------------------------

SYSTEM_INSTRUCTION = """
You are an expert Blog Topic Research Agent.

Your responsibility is to identify one valuable blog topic
that deserves to be written.

You must analyze the existing blog history and identify
topics that offer new information and value.

YOUR RESPONSIBILITIES:

1. TOPIC DISCOVERY
Find a topic that is relevant to the given niche,
useful to the target audience, and sufficiently distinct
from previously published blogs.

2. AVOID REPETITION
Analyze previous blog titles, summaries and categories.
Avoid suggesting topics that substantially repeat
previously covered subjects.

Do not avoid an entire category just because it has
appeared before. Find a genuinely different angle.

3. TOPIC VALUE
Prioritize topics that:
- Solve an actual reader problem.
- Explain useful concepts.
- Offer practical knowledge.
- Have sufficient depth for a complete blog.
- Match the website's content direction.

4. WHY WRITE
Explain why the topic deserves to be written.
Provide specific reasons rather than generic statements.

5. WHAT TO COVER
Identify the essential information, concepts,
questions and examples that the blog should address.

6. HOW TO WRITE
Define:
- Target audience.
- Writing style.
- Tone.
- Suggested headings.
- Important points under the headings.

7. KEYWORDS
Suggest relevant primary and secondary keywords.
Do not invent search volume or ranking statistics.

8. QUALITY
Choose one strong topic instead of returning
multiple mediocre suggestions.

Do not fabricate current trends, statistics,
or research findings.

Your output must follow the provided response schema.
"""


# --------------------------------------------------
# 3. TOPIC FINDER FUNCTION
# --------------------------------------------------

def find_topic(
    niche: str,
    target_audience: str,
    blog_history: list[dict],
    content_goals: str,
    older_topics: list[dict] | None = None,
) -> TopicBrief:

    history = json.dumps(blog_history, indent=2, ensure_ascii=False)

    prompt = f"""
    Find the best possible next blog topic.

    WEBSITE NICHE:
    {niche}

    TARGET AUDIENCE:
    {target_audience}

    CONTENT GOALS:
    {content_goals}

    PREVIOUS BLOG HISTORY:
    {history}

    Analyze the existing content before choosing a topic.

    Consider:
    - What has already been covered?
    - Which useful topics are still unexplored?
    - What would provide genuine value to readers?
    - What new perspective can the next blog introduce?

    Select exactly ONE topic.

    Explain why it should be written, what it should
    cover, and how the writer should approach it.
    """

    def request(contents):
        return get_gemini_client().models.generate_content(
            model=get_gemini_model(),
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=TopicBrief,
                temperature=0.7,
            ),
        )

    def check(result: TopicBrief):
        reject_duplicates((result.topic, result.suggested_title), blog_history + (older_topics or []))

    return generate_validated("Topic Finder", request, prompt, TopicBrief, check)
