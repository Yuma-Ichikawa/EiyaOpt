# From documents to a proven plan

Drop your spreadsheets, write one sentence, press **Find the best plan**. An AI reads the material and writes the model. EiyaOpt solves it, proves the answer and calculates what you gain.

```mermaid
flowchart LR
  A[Tables, Word, PDF,<br>your words] --> B[Read<br>every sentence]
  B --> C[Recipe<br>one mark per rule]
  C --> D[Model<br>from every row]
  D --> E[Solve<br>and prove]
  E --> F[Compare with today]
  C -. mistakes .-> C
```

## Choose an AI

| | Good for | Your documents |
| --- | --- | --- |
| **On this computer** | Privacy, no cost, no network. EiyaOpt downloads a model once and runs it with [llama.cpp](https://github.com/ggml-org/llama.cpp), on the graphics processor of a Mac or on any CPU | stay on this computer |
| **Claude** | Long documents, pictures, unusual rules | go to Anthropic under your API key |
| **Another server** | Ollama, LM Studio, vLLM, or any service with the OpenAI chat protocol | go to that server |

Any GGUF file works. Files in the folders of LM Studio, llama.cpp and Hugging Face appear in the list by themselves. Small models make more mistakes than large ones, so read **How it was read** before you rely on a plan.

## Why you can check the result

A language model can misread a sentence. EiyaOpt makes that visible.

- **No copied numbers.** The AI sees the columns, a few rows and the range of each column. It writes rules such as `row["hours"] * make[row["product"]]`, and a program applies them to every row.
- **Every sentence is accounted for.** Your text is numbered, and each sentence must become a rule, the goal, today's plan or background. What is left is shown to you.
- **Every rule is in the model.** Each rule needs a marked line in the recipe. If one is missing, the AI has to add it.
- **Unknown numbers are flagged.** A number in the recipe that appears nowhere in your material is listed.
- **The words are checked too.** A sentence of the summary that contains a number the calculation does not know is removed.
- **The proof is about the model.** The seal says that no better plan exists *for the rules as they were read*.

The recipe is a small part of Python and runs in an interpreter of its own. It cannot open files, use the network or reach anything else, and its time and memory are limited. Instructions hidden in a document can therefore do no harm beyond a wrong model.

## What you gain

If your material contains today's plan, the result is compared with it, including the rules that today's plan breaks. Otherwise EiyaOpt builds the plan of a careful person without a solver: meet each requirement in turn with the cheapest option that is left, then add what pays most. Both values are calculated, never estimated by the AI.

Time saved follows from what you enter: how long the task takes by hand, and how often.

## Next week

**Use new data** runs the same recipe on new files without an AI, in seconds. **Change something** sends a wish such as “Ann cannot work on Monday” together with the recipe.

## Command line

```bash
eiya plan staff.csv need.csv -g "Cover every day at the lowest wages" -o plan.xlsx
```

`--ai` takes `claude`, a `.gguf` file or the address of a server. Without it, the choice made in the Studio is used.

## HTTP

`POST /api/plan` takes `{"goal": "…", "files": [{"name": "staff.csv", "content": "<base64>"}]}` and streams the steps, then the result. Pass `recipe` to repeat a finished one without an AI. On a server for several people, the operator sets the AI with `EIYAOPT_AI`, for example `claude:claude-opus-5-6` or `http://10.0.0.5:8000/v1#my-model`.

## Files

CSV, TSV, Excel, Word, PDF with text, plain text and Markdown. Claude also reads pictures of tables. Titles above a table, empty rows and several tables on one sheet are fine.
