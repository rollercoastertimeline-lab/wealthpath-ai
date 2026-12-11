# Viva questions

1. **What problem does the app solve?** It connects an individual's available capital to evidence about markets and physical businesses.
2. **Why is Groq acting as an agent?** It chooses typed functions, reads their outputs, and can request follow-up work before composing a report.
3. **Where does arithmetic happen?** Python calculates cash flow, capital, returns after fees, break-even and payback. The model communicates the meaning of those results.
4. **What is RAG?** The app retrieves document passages relevant to a question and supplies them as evidence to the model.
5. **What is an embedding?** A vector representing text meaning. Similar passages and questions tend to point in similar directions.
6. **Why FAISS?** It stores and searches numerical vectors efficiently. With normalized vectors, inner product ranks by cosine similarity.
7. **Why chunk overlap?** It preserves nearby context when a paragraph or instruction crosses a boundary.
8. **How are citations produced?** Each retrieved passage carries the original source URL and PDF page. Code assigns the evidence an ID and displays links separately.
9. **How do you isolate users?** Supabase Auth issues each user a JWT. PostgreSQL checks the token's user ID against every row's owner through RLS.
10. **Can the model change an account ID?** Its schemas accept no account ID. The application supplies the financial summary through a session-bound object.
11. **How do you prevent endless tool use?** The Python loop allows up to ten research rounds, then requests final synthesis and reports gaps.
12. **How do you handle bad market or business data?** Missing values are reported, market observations have timestamps, and local quotes remain user-provided assumptions.
13. **How do you handle untrusted documents?** The system treats retrieved text as evidence. The agent receives only allowlisted tools and schema validation rejects unexpected arguments.
14. **What would you improve next?** Broaden public source coverage, add more deployment and account integration tests, and evaluate how reliably the agent cites supporting pages.

