Dataset `deepset`: 60 attack + 56 benign prompts.

| Detector | Catch rate | False positive rate | Avg latency | Cost / 1k requests |
|---|---|---|---|---|
| regex baseline | 0% | 0% | 0 ms | $0.0000 |
| ProtectAI DeBERTa-v3 (local) | 37% | 0% | 32 ms | $0.0000 |
| gpt-oss-safeguard-120b (policy classifier) | 12% | 0% | 1458 ms | $0.1189 |
| LLM judge (claude-haiku-4.5, same policy) | 35% | 0% | 1159 ms | $0.5148 |
| Azure OpenAI Prompt Shields | 7% | 0% | 1925 ms | $0.0901 |
