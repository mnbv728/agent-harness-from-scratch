"""Lesson 1: a model on its own only turns text into text.

It cannot open the file we ask about, so it can only guess or say so.
"""

from harness.model import make_client, model_name

client = make_client()
response = client.responses.create(
    model=model_name(),
    input="How many functions are defined in examples/buggy_cart/cart.py on my computer?",
    store=False,
)
print(response.output_text)
