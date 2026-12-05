# model voice model-voice-v1: evaluation report
Dataset: OmarAhmedSobhy/egyption-with-emotion-dataset (3822 rows, 3813 after cleaning). Labels are HuBERT pseudo-labels, not human annotations.
Split: random_stratified (NOT speaker independent). No feasible speaker-independent split. Same speaker (diarization id) can appear in train and test, so test scores do NOT measure generalization to unseen speakers.
Selected experiment: whisper_small__ce_weighted (best validation macro-F1 0.8244), backbone openai/whisper-small
Test (n=382): accuracy 0.8901, macro-F1 0.8077 (95% CI 0.752 to 0.857), weighted-F1 0.8857, balanced accuracy 0.8026
Baselines (test): majority macro-F1 0.2808; frozen encoder + logistic regression macro-F1 0.7424
These numbers measure agreement with HuBERT labels, not real-world emotion recognition accuracy.
This is vocal emotion / well-being indication for Aml, not a psychological or medical diagnosis. The stress indicator is experimental and unvalidated.
Debug run: False
