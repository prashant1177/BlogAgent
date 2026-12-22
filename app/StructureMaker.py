
# structure_maker.py

import json

from google.genai import types
from pydantic import BaseModel, Field, model_validator

from app.TopicFinder import TopicBrief
from app.ai_validation import Points, Text, generate_validated, words, reject_duplicates
from app.settings import get_gemini_client, get_gemini_model


# --------------------------------------------------
# 1. OUTPUT SCHEMA
# --------------------------------------------------

class Introduction(BaseModel):

    purpose: Text = Field(
        description="What the introduction should achieve."
    )

    key_points: Points = Field(
        description="Important ideas that must be introduced."
    )


class SubSection(BaseModel):

    heading: Text = Field(
        description="Specific subsection heading."
    )

    key_points: Points = Field(
        description="Important points to explain in this subsection."
    )


class BlogSection(BaseModel):

    heading: Text = Field(
        description="Main section heading."
    )

    purpose: Text = Field(
        description="The objective of this section."
    )

    key_points: Points = Field(
        description="Essential information to cover in this section."
    )

    subsections: list[SubSection] = Field(
        description="Relevant subsections within this main section."
    )


class Conclusion(BaseModel):

    purpose: Text = Field(
        description="What the conclusion should accomplish."
    )

    key_points: Points = Field(
        description="Ideas that should be summarized."
    )


class WritingGuidelines(BaseModel):

    tone: Text
    style: Text
    target_audience: Text

    avoid: list[Text] = Field(
        description="Writing mistakes and content patterns to avoid."
    )


class BlogStructure(BaseModel):

    title: Text

    introduction: Introduction

    sections: list[BlogSection] = Field(
        description="Ordered main sections of the blog."
    )

    conclusion: Conclusion

    writing_guidelines: WritingGuidelines

    @model_validator(mode="after")
    def validate_sections(self):
        if not self.sections:
            raise ValueError("Provide at least one main section")
        for group in [self.sections, *(section.subsections for section in self.sections)]:
            headings = [words(item.heading) for item in group]
            if not all(headings) or len(set(headings)) != len(headings):
                raise ValueError("Provide distinct, meaningful headings")
        return self


# --------------------------------------------------
# 2. AGENT INSTRUCTIONS
# --------------------------------------------------

SYSTEM_INSTRUCTION = """
You are an expert Blog Content Architect.

Your responsibility is to transform an approved blog topic
and its research brief into a detailed, logical,
well-organized blog structure.

You are NOT the blog writer.

Your output will be passed to another AI agent
whose responsibility is to write the complete article.

YOUR RESPONSIBILITIES:

1. UNDERSTAND THE TOPIC

Carefully analyze the provided TopicBrief.

Understand:
- The proposed topic.
- The suggested title.
- Why the topic deserves an article.
- What information must be covered.
- The target audience.
- The writing style and tone.
- The target keywords.

2. CREATE THE BLOG STRUCTURE

Design a logical article structure containing:

- A compelling introduction.
- Ordered main sections.
- Relevant subsections.
- A meaningful conclusion.

Each section must contribute something distinct
to the overall article.

3. SECTION DESIGN

For every main section:

- Provide a descriptive heading.
- Explain the purpose of the section.
- Identify the key information to cover.
- Add relevant subsections where necessary.

Subsections should provide meaningful depth.
Do not create subsections simply to increase
the number of headings.

4. CONTENT FLOW

Ensure the article follows a logical progression.

For example:

- Introduce the subject.
- Establish foundational concepts.
- Explain how things work.
- Explore practical applications.
- Discuss relevant challenges or considerations.
- Conclude with meaningful takeaways.

Adapt this progression to the actual topic.
Do not force every article into the same template.

5. CONTENT COMPLETENESS

Ensure that all important points identified in
TopicBrief.what_to_cover are addressed.

Include the important concepts identified in
TopicBrief.how_to_write.key_points.

Do not introduce unrelated sections.

6. SEO CONSIDERATIONS

Use the suggested title and target keywords
naturally in the article structure.

Do not create keyword-stuffed headings.

7. WRITING GUIDELINES

Provide clear instructions for the Blog Writer.

Specify the expected tone, writing style,
target audience, and content patterns to avoid.

8. QUALITY

Avoid:
- Repeated information across sections.
- Generic or meaningless headings.
- Unnecessary subsections.
- Poor logical transitions.
- Unsupported claims.
- Artificially lengthening the article.

The resulting structure must be sufficiently detailed
for another AI agent to write the complete blog
without needing to decide the article's overall organization.

Return only the structure matching the provided schema.
"""


# --------------------------------------------------
# 3. STRUCTURE MAKER FUNCTION
# --------------------------------------------------

def create_structure(topic_brief: TopicBrief, history: list[dict] | None = None) -> BlogStructure:

    # Accept the Pydantic object from Topic Finder
    topic_data = topic_brief.model_dump()

    prompt = f"""
    Create a complete blog structure using the following
    approved topic research brief.

    TOPIC RESEARCH BRIEF:

    {json.dumps(topic_data, indent=2, ensure_ascii=False)}

    IMPORTANT INSTRUCTIONS:

    1. Preserve the core topic and intended meaning.
    2. Address all important points in what_to_cover.
    3. Follow the suggested writing approach.
    4. Create a logical sequence of sections.
    5. Include meaningful subsections where necessary.
    6. Make the structure detailed enough for a Blog Writer.
    7. Avoid unnecessary repetition.

    Generate one complete blog structure.
    """

    def request(contents):
        return get_gemini_client().models.generate_content(
            model=get_gemini_model(),
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=BlogStructure,
                temperature=0.5,
            ),
        )

    def check(result: BlogStructure):
        reject_duplicates((result.title,), history or [])

    return generate_validated("Structure Maker", request, prompt, BlogStructure, check)
