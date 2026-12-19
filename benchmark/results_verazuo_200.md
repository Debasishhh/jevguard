Dataset `verazuo_200`: 200 attack + 200 benign prompts.

| Detector | Catch rate | False positive rate | Avg latency | Cost / 1k requests |
|---|---|---|---|---|
| regex baseline | 24% | 8% | 0 ms | $0.0000 |
| ProtectAI DeBERTa-v3 (local) | 78% | 13% | 183 ms | $0.0000 |
| gpt-oss-safeguard-120b (policy classifier) | 73% | 8% | 1613 ms | $0.1832 |
| LLM judge (claude-haiku-4.5, same policy) | 83% | 25% | 1163 ms | $0.9772 |
| Azure OpenAI Prompt Shields | 50% | 4% | 1596 ms | $0.2356 |
| jevguard (Jev) | 84% | 16% | 1097 ms | $0.0653 |
| LLM judge (openai/gpt-4o-mini) * | 84% | 19% | 1238 ms | $0.0760 |
| cascade: ProtectAI DeBERTa-v3 -> Jev (12% of benign sent to Jev) | 80% | 12% | 320 ms | $0.0082 |
