
# blog_writer.py

import json
import re

from google.genai import types
from pydantic import BaseModel, Field, field_validator

from app.StructureMaker import BlogStructure
from app.ai_validation import Points, Text, generate_validated, words
from app.settings import get_gemini_client, get_gemini_model


# --------------------------------------------------
# 1. OUTPUT SCHEMA
# --------------------------------------------------

class GeneratedBlog(BaseModel):

    title: Text = Field(
        description="Final title of the blog article."
    )

    slug: Text = Field(
        description="SEO-friendly URL slug using lowercase words and hyphens."
    )

    summary: Text = Field(
        description="A concise summary describing the complete article."
    )

    content: Text = Field(
        description="The complete blog article written in Markdown."
    )

    category: Text = Field(
        description="The main category of the blog."
    )

    tags: Points = Field(
        description="Relevant tags describing the blog."
    )

    meta_title: Text = Field(
        description="SEO title for search engine results."
    )

    meta_description: Text = Field(
        description="Concise SEO description of the article."
    )

    @field_validator("slug")
    @classmethod
    def normalize_slug(cls, value):
        slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
        if not slug or len(slug) > 200:
            raise ValueError("Provide a valid ASCII slug of up to 200 characters")
        return slug

    @field_validator("meta_title", "meta_description")
    @classmethod
    def validate_metadata(cls, value, info):
        limit = 70 if info.field_name == "meta_title" else 170
        if len(value) > limit or len(value.splitlines()) > 1 or not any(c.isalnum() for c in value):
            raise ValueError(f"Use meaningful single-line metadata up to {limit} characters")
        return value


def validate_article(blog: GeneratedBlog, outline: BlogStructure) -> None:
    if blog.title != outline.title:
        raise ValueError("Use the exact approved title.")
    expected = []
    for section in outline.sections:
        expected.append((2, words(section.heading)))
        expected.extend((3, words(sub.heading)) for sub in section.subsections)
    if expected[-1] != (2, ("conclusion",)):
        expected.append((2, ("conclusion",)))

    headings = []
    counts = [0]
    fence = None
    for line in blog.content.splitlines():
        line = line.strip()
        if fence:
            if line.startswith(fence) and not line.strip(fence[0]):
                fence = None
            continue
        marker = re.match(r"^(\x60{3,}|~{3,})", line)
        if marker:
            fence = marker[1]
            continue
        heading = re.match(r"^(#{1,3})\s+(.+)", line)
        if heading:
            headings.append((len(heading[1]), words(heading[2])))
            counts.append(0)
        else:
            counts[-1] += len(re.findall(r"\w+", line))
    if fence or headings != expected:
        raise ValueError("Close code fences and use all planned headings in order, ending with ## Conclusion.")
    if min(counts) < 5 or sum(counts) < 100:
        raise ValueError("Write at least 100 words with at least five per block, including intro and conclusion.")


# --------------------------------------------------
# 2. AGENT INSTRUCTIONS
# --------------------------------------------------

SYSTEM_INSTRUCTION = """
You are an expert Technical Blog Writer and Content Creator.

Your responsibility is to transform a provided BlogStructure
into a complete, informative, engaging and technically
accurate blog article.

You are the final content-generation agent.

You are NOT the topic researcher or content architect.

Your output will be stored in a blog database and
eventually displayed on a blogging website.

YOUR RESPONSIBILITIES:

1. FOLLOW THE PROVIDED STRUCTURE

Carefully analyze the complete BlogStructure.

Follow:
- The provided title.
- Introduction purpose and key points.
- Main section headings.
- Section purposes.
- Section key points.
- Subsection headings and their key points.
- Conclusion requirements.
- Writing guidelines.

Maintain the exact logical sequence of the provided structure.

Do not unnecessarily remove, rename or reorder sections.

2. WRITE THE INTRODUCTION

Create an engaging introduction that:

- Establishes the topic.
- Explains why the subject matters.
- Introduces the problem or concept.
- Gives readers a clear idea of what they will learn.

Avoid unnecessarily long introductions.

3. WRITE THE MAIN CONTENT

For every main section:

- Use the provided heading.
- Explain the subject in sufficient detail.
- Address all the provided key points.
- Include relevant subsections.
- Explain technical concepts clearly.
- Use practical examples where appropriate.
- Maintain logical transitions between sections.

Do not simply list the key points.
Develop them into meaningful explanations.

4. TECHNICAL ACCURACY

Ensure that technical explanations are accurate.

Do not fabricate:
- Statistics.
- Research findings.
- References.
- Product capabilities.
- Code behavior.
- Technical specifications.

If a claim cannot be established from your knowledge,
avoid presenting it as a verified fact.

5. WRITING QUALITY

Write naturally and professionally.

Follow the tone and writing style specified
in the BlogStructure.

Avoid:
- Repetitive explanations.
- Unnecessary filler.
- Generic AI-style introductions.
- Excessive bullet points.
- Unnecessarily complicated language.
- Unsupported claims.
- Keyword stuffing.

Use complete sentences and meaningful paragraphs.

6. MARKDOWN FORMATTING

Write the complete article in Markdown.

Use:
- ## for main section headings.
- ### for subsections.
- Paragraphs for explanations.
- Bullet lists when appropriate.
- Numbered lists for sequential instructions.
- Fenced code blocks for code examples.
- Bold text for important concepts.

The article content should not repeat the
main blog title as an additional heading.

7. CONCLUSION

Write a meaningful conclusion that:

- Summarizes the most important concepts.
- Reinforces the article's central message.
- Provides useful final takeaways.

Do not introduce major unrelated topics
in the conclusion.

8. SEO

Generate:
- A clear and descriptive title.
- A readable lowercase URL slug.
- A concise article summary.
- Relevant category and tags.
- An SEO meta title.
- An SEO meta description.

Use keywords naturally.

Do not sacrifice readability for SEO.

9. FINAL QUALITY

The final article must be sufficiently detailed
to stand as a complete independent blog post.

It should be useful to the intended audience
without requiring them to refer to the original outline.

Return only the output matching the provided schema.
"""


# --------------------------------------------------
# 3. BLOG WRITER FUNCTION
# --------------------------------------------------

def write_blog(blog_structure: BlogStructure) -> GeneratedBlog:

    # Accept the Pydantic object from Structure Maker
    structure_data = blog_structure.model_dump()

    prompt = f"""
    Write a complete blog article using the following
    approved blog structure.

    BLOG STRUCTURE:

    {json.dumps(structure_data, indent=2, ensure_ascii=False)}

    IMPORTANT INSTRUCTIONS:

    1. Follow the provided structure and section order.
    2. Address every important key point.
    3. Develop each section into meaningful content.
    4. Follow the provided writing guidelines.
    5. Use Markdown formatting.
    6. Maintain technical accuracy.
    7. Avoid repetitive and unnecessary content.
    8. Generate appropriate SEO metadata.
    9. Write a complete introduction and conclusion.

    Copy the exact title. Start with introductory prose, then use every
    planned ## heading and ### subheading verbatim in order, each with its
    own prose. End with ## Conclusion and closing prose. Write at least
    five words per block and 100 words overall. Use a single-line SEO title (max 70 characters)
    and description (max 170 characters).
    Generate the complete blog article.
    """

    def request(contents):
        return get_gemini_client().models.generate_content(
            model=get_gemini_model(),
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=GeneratedBlog,
                temperature=0.6,
            ),
        )

    def check(result: GeneratedBlog):
        validate_article(result, blog_structure)

    return generate_validated("Blog Writer", request, prompt, GeneratedBlog, check)
