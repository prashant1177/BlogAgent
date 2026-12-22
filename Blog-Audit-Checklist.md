# AI-Powered Autonomous Blog Generation System
## Application Audit & Development Checklist

### 1. Project Objective

Build an autonomous AI-powered blogging application that generates and stores one high-quality blog every day at 6:00 AM IST.

The application should use multiple specialized AI agents that work sequentially to research a topic, design its structure, write the complete article, and save the final blog to MongoDB.

The system should also provide APIs to retrieve, filter, update, and delete generated blogs.

**Primary workflow:**

Cron Scheduler → Topic Finder → Structure Maker → Blog Writer → Blog Service → MongoDB

---

### 2. Project Configuration

- [ ] Verify that imports are correct and consistent.
- [ ] Verify that environment variables are loaded correctly.
- [ ] Ensure API keys and database credentials are never hardcoded.
- [ ] Check that dependencies are listed in `requirements.txt`.
- [ ] Remove unused imports, redundant code, and duplicate implementations.

### 3. Topic Finder Agent

Responsibility: Identify one valuable blog topic based on the website niche, target audience, content goals, and previously published blogs.

- [ ] Accept the website niche as input.
- [ ] Accept the target audience as input.
- [ ] Accept previous blog titles, summaries, and categories.
- [ ] Identify topics that have not already been covered.
- [ ] Avoid suggesting duplicate or substantially similar topics.
- [ ] Generate one strong topic rather than multiple unrelated suggestions.
- [ ] Generate an appropriate blog title.
- [ ] Explain why the topic deserves to be written.
- [ ] Explain what the blog should cover.
- [ ] Define the target audience, writing style, and tone.
- [ ] Suggest relevant headings and key points.
- [ ] Generate relevant SEO keywords.
- [ ] Return a structured Pydantic `TopicBrief` object.
- [ ] Handle Gemini API failures, rate limits, and invalid responses.
- [ ] Support retries and fallback providers where configured.

### 4. Structure Maker Agent

Responsibility: Convert the Topic Finder's output into a detailed and logically organized blog blueprint.

- [ ] Accept the `TopicBrief` object directly.
- [ ] Preserve the original topic and intended article direction.
- [ ] Generate a suitable article title.
- [ ] Generate an introduction plan.
- [ ] Generate logically ordered main sections.
- [ ] Define the purpose of every section.
- [ ] Identify key points for every section.
- [ ] Generate relevant subsections.
- [ ] Ensure all important points from the Topic Finder are addressed.
- [ ] Generate a meaningful conclusion plan.
- [ ] Include writing guidelines for the Blog Writer.
- [ ] Consider SEO keywords naturally.
- [ ] Avoid repetitive headings and unnecessary sections.
- [ ] Return a structured Pydantic `BlogStructure` object.
- [ ] Handle API failures and invalid structured output.

### 5. Blog Writer Agent

Responsibility: Generate the complete blog article using the approved BlogStructure.

- [ ] Accept the `BlogStructure` object directly.
- [ ] Follow the approved title and section sequence.
- [ ] Write a complete introduction.
- [ ] Develop every main section in sufficient detail.
- [ ] Address all important key points.
- [ ] Include relevant subsections.
- [ ] Provide practical examples where appropriate.
- [ ] Ensure technical and factual accuracy.
- [ ] Avoid fabricated statistics and unsupported claims.
- [ ] Maintain the specified tone and writing style.
- [ ] Generate a meaningful conclusion.
- [ ] Format the article using Markdown.
- [ ] Generate a readable SEO-friendly slug.
- [ ] Generate a concise blog summary.
- [ ] Generate category and relevant tags.
- [ ] Generate SEO meta title and meta description.
- [ ] Return a structured Pydantic `GeneratedBlog` object.
- [ ] Validate that the article content is not empty.
- [ ] Handle API failures and invalid responses.

### 6. Blog Orchestrator

Responsibility: Coordinate the complete workflow.

- [ ] Execute Topic Finder first.
- [ ] Pass Topic Finder output directly to Structure Maker.
- [ ] Pass Structure Maker output directly to Blog Writer.
- [ ] Pass Blog Writer output directly to the Blog Service.
- [ ] Avoid unnecessary intermediate database storage.
- [ ] Stop execution if an agent fails.
- [ ] Log the status of every pipeline stage.
- [ ] Return the final saved blog document.
- [ ] Handle and propagate execution failures appropriately.
- [ ] Prevent accidental duplicate blog creation.
- [ ] Ensure the pipeline can be manually triggered for testing.

### 7. MongoDB Database

Responsibility: Manage database connections and store completed blogs.

- [ ] Establish a reusable MongoDB connection.
- [ ] Use environment variables for the connection URI.
- [ ] Select the correct database and collection.
- [ ] Create a unique index on the blog slug.
- [ ] Validate incoming `GeneratedBlog` data.
- [ ] Convert Pydantic objects into MongoDB-compatible dictionaries.
- [ ] Generate MongoDB ObjectIds.
- [ ] Add backend-controlled metadata.
- [ ] Add creation and update timestamps.
- [ ] Add publication status.
- [ ] Store the source as `ai_generated`.
- [ ] Insert completed blogs into the `blogs` collection.
- [ ] Return the inserted document with its ID.
- [ ] Handle duplicate slugs and database failures.
- [ ] Implement clean database connection shutdown.

**Expected MongoDB document:**

{
  "_id": "ObjectId",
  "title": "Blog title",
  "slug": "blog-title",
  "summary": "Blog summary",
  "content": "Complete Markdown article",
  "category": "Technology",
  "tags": [],
  "meta_title": "SEO title",
  "meta_description": "SEO description",
  "status": "draft",
  "source": "ai_generated",
  "created_at": "UTC timestamp",
  "updated_at": "UTC timestamp"
}

### 8. Blog Management APIs

Responsibility: Provide REST APIs to manage generated blogs.

- [ ] `GET /blogs` — Retrieve all blogs.
- [ ] `GET /blogs/{id}` — Retrieve a blog by MongoDB ID.
- [ ] `GET /blogs/search` — Filter blogs by category, tags, date, and status.
- [ ] `POST /blogs` — Create a blog manually.
- [ ] `PATCH /blogs/{id}` — Update an existing blog.
- [ ] `DELETE /blogs/{id}` — Delete a blog.
- [ ] Validate request and response schemas.
- [ ] Handle invalid ObjectIds.
- [ ] Return appropriate HTTP status codes.
- [ ] Implement pagination.
- [ ] Implement sorting.
- [ ] Ensure database errors are handled properly.

### 9. Cron Scheduler

Responsibility: Execute the complete blog pipeline automatically.

- [ ] Use APScheduler or an equivalent scheduler.
- [ ] Schedule one daily execution at 6:00 AM.
- [ ] Use the `Asia/Kolkata` timezone.
- [ ] Trigger the existing blog pipeline once per scheduled run.
- [ ] Prevent overlapping executions.
- [ ] Handle missed executions.
- [ ] Log scheduled execution and completion.
- [ ] Handle failed pipeline executions.
- [ ] Ensure the scheduler runs continuously.
- [ ] Support graceful shutdown.

### 10. Reliability and Error Handling

- [ ] Handle Gemini 429 and 503 errors.
- [ ] Implement exponential backoff for temporary failures.
- [ ] Configure an alternative AI provider if necessary.
- [ ] Avoid unnecessary retries for invalid requests.
- [ ] Handle MongoDB connection failures.
- [ ] Handle duplicate blog slugs.
- [ ] Prevent duplicate daily execution.
- [ ] Ensure a failed pipeline does not insert incomplete blogs.
- [ ] Log meaningful error messages.
- [ ] Keep secrets out of logs.
- [ ] Consider execution history and recovery from failed stages.

### 11. Testing

- [ ] Test Topic Finder independently.
- [ ] Test Structure Maker independently.
- [ ] Test Blog Writer independently.
- [ ] Test the complete pipeline.
- [ ] Test MongoDB insertion independently.
- [ ] Test all blog management APIs.
- [ ] Test invalid AI responses.
- [ ] Test Gemini rate limits and server failures.
- [ ] Test duplicate slug handling.
- [ ] Test database connection failures.
- [ ] Test manual pipeline execution.
- [ ] Test scheduled execution.
- [ ] Verify that the final MongoDB document contains all required fields.

### 12. Final Application Requirements

The finished application should:

- Generate one blog automatically every day at 6:00 AM IST.
- Pass structured outputs directly between agents.
- Store only the final completed blog in the blogs collection.
- Maintain a consistent MongoDB document structure.
- Support manual blog generation.
- Support retrieving and filtering published or draft blogs.
- Provide update and delete operations.
- Handle failures without corrupting existing data.
- Be maintainable and ready for future expansion.

---

# Instructions to Codex

I am providing you with my existing project folders and source code.

Your task is to perform a complete technical audit against the checklist above.

**Important instructions:**

1. Keep the existing project layout and architecture unchanged. Focus the audit on runtime behavior and data flow.
2. Do not immediately rewrite or replace existing files.
3. Identify what is already implemented correctly.
4. Identify missing functionality, incorrect implementations, bugs, and unnecessary complexity.
5. Check imports, function signatures, Pydantic models, synchronous/asynchronous compatibility, database operations, and scheduler configuration.
6. Pay special attention to the data flow between Topic Finder, Structure Maker, Blog Writer, and MongoDB.
7. Check whether the application can actually execute the complete workflow from start to finish.
8. Identify any security, reliability, and scalability concerns.
9. Do not introduce LangChain, CrewAI, or other orchestration frameworks unless there is a clear technical reason.
10. Prefer the existing Google GenAI SDK, Pydantic, FastAPI, and MongoDB.

**First deliverable:**

Before modifying any code, provide an audit report containing:

- Current implementation status.
- Completed checklist items.
- Missing checklist items.
- Critical bugs.
- Recommended fixes for each issue.
- Priority classification: Critical, High, Medium, and Low.

**Second deliverable:**

After presenting the audit report, propose a step-by-step implementation plan. Wait for my approval before making substantial changes.

The objective is to improve the functionality and reliability of my existing application.
