# Architecture

A hiring manager needs to know which parts of a recommendation can be defended with actual advertisements. TalentScout separates model judgments from arithmetic. A typed LangGraph StateGraph interprets a request, plans a search and lets a tool-bound model choose approved title variants and pages. The Adzuna adapter validates each call and normalizes the response. Parallel workers classify relevance and extract explicitly requested skills. A conditional edge compares the relevant count with the minimum and permits at most two title expansions. The report node computes global statistics from individual observations, checks evidence references, then renders the same Pydantic brief as JSON and Markdown.

# Human-in-the-loop

An ambiguous request routes to a question-preparation node, then to an interrupt. The interface shows those questions and resumes the checkpoint with `Command(resume=answer)` on the original thread. The graph merges the answer and reassesses clarity. Two inconclusive answers end the run with a request for more information. A second, optional interrupt accepts an edited plan or cancellation before fetching begins. Both interrupt nodes can replay safely because model calls and network operations take place elsewhere. A separate Store remembers explicitly selected preferences across threads during the session.

# Failure modes

Ranked search results cover only part of a market. Truncated descriptions can conceal mandatory skills or compensation, and semantic classification can misread either. Each batch contributes an ID-keyed map. Failed extractions are listed separately. Unknown salary periods, estimated salaries and different currencies stay outside the annual pay distribution. Sparse evidence lowers confidence. The outlook describes employer demand, and cannot establish applicant supply or time-to-hire. A transport failure preserves earlier pages. Exhausted cloud quota stops new cloud calls in that run. Memory and unfinished work disappear when the process or session ends.

# What’s next

A labeled collection of unseen roles and geographies would let us measure precision, missed relevant ads, and skill extraction errors. A richer skill taxonomy and licensed second jobs source would improve coverage. Privacy-scoped persistent checkpoints would support longer research sessions. Candidate-supply data would enable a stronger hiring-difficulty estimate. Measuring tokens, latency and evidence recovered per additional page would guide more efficient search and batching decisions.
