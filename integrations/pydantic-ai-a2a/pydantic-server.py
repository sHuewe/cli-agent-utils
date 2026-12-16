"""Expose a genuine Pydantic AI agent using FastA2A and A2A 1.0 JSON-RPC."""
import os

from fasta2a.pydantic_ai import agent_to_a2a
from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

model = OpenAIChatModel(
    os.environ["MODEL_NAME"],
    provider=OpenAIProvider(base_url="https://openrouter.ai/api/v1",
                            api_key=os.environ["OPENROUTER_API_KEY"]),
)
agent = Agent(model, system_prompt=(
    "You answer questions about the fictional Northtrail support policy. "
    "NT-R28 Ridge 28: a 24-month warranty applies to manufacturing defects; "
    "normal wear and accidental damage are excluded. A seam torn at month 18 "
    "can be covered when inspection confirms a manufacturing defect. "
    "The customer must provide proof of purchase and contact support for inspection. "
    "Do not invent exceptions or additional terms."))
app = agent_to_a2a(agent, name="Northtrail support specialist",
                   description="Answers questions about the Northtrail warranty and repair process.",
                   url="https://pydantic-specialist:8443/")
# FastA2A defaults both media types to application/json. Our cli-agent
# intentionally requires text/plain in the published Agent Card.
app.default_input_modes = ["text/plain"]
app.default_output_modes = ["text/plain"]
