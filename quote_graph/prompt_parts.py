"""Prompt paragraphs shared by several prompts."""

SPEAKERS_NOTE = """Every line of the conversation is tagged with who said it:
- "Customer: " is information from the customer's side: either the customer's own words or the salesperson relaying them.
- "Sales: " is our own salesperson: their views, suggestions and questions.
- "AI: " is what you said earlier.
The salesperson works for us, so what "Sales: " says counts exactly like what the customer says.
"The turn to analyse" may hold a "Customer: " line, a "Sales: " line, or both; "this message" below means the whole turn."""

SALES_FIRST = """When "Customer: " and "Sales: " disagree about the same item within one turn, record what "Sales: " says:
the salesperson has read the customer's words and changed them on purpose. This includes the salesperson overruling the customer
(e.g. customer "needs cellular so it reports on its own", sales "no cellular, Bluetooth is enough" -> record "Bluetooth is enough").
If the "Sales: " line is a question asking for your opinion (e.g. "Shall we set it to 100 units? What do you think?"),
it is a discussion, not a decision: record what "Customer: " says and treat the whole sentence as a question to you."""
