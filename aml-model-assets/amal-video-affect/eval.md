# Evaluation on held-out actors

Checkpoint: `/content/drive/MyDrive/video's for model amal/amal-video-affect/runs/baseline_effnet_b0_v1/best.pt`  
Split: `test`

## ravdess

n = 320, accuracy = 0.7500, macro-F1 = 0.7382, majority-class baseline accuracy = 0.2000 (macro-F1 0.0556, class `happy`)

| class | precision | recall | F1 | support |
| --- | --- | --- | --- | --- |
| angry | 0.803 | 0.891 | 0.844 | 64 |
| disgust | 0.547 | 0.906 | 0.682 | 32 |
| fear | 0.804 | 0.641 | 0.713 | 64 |
| happy | 1.000 | 0.734 | 0.847 | 64 |
| neutral | 0.941 | 0.500 | 0.653 | 32 |
| sad | 0.617 | 0.781 | 0.690 | 64 |

Confusion matrix (rows = true, cols = predicted):

| true \ pred | angry | disgust | fear | happy | neutral | sad |
| --- | --- | --- | --- | --- | --- | --- |
| angry | 57 | 0 | 1 | 0 | 1 | 5 |
| disgust | 0 | 29 | 1 | 0 | 0 | 2 |
| fear | 7 | 5 | 41 | 0 | 0 | 11 |
| happy | 0 | 13 | 0 | 47 | 0 | 4 |
| neutral | 5 | 0 | 2 | 0 | 16 | 9 |
| sad | 2 | 6 | 6 | 0 | 0 | 50 |

## combined

n = 320, accuracy = 0.7500, macro-F1 = 0.7382, majority-class baseline accuracy = 0.2000 (macro-F1 0.0556, class `happy`)

| class | precision | recall | F1 | support |
| --- | --- | --- | --- | --- |
| angry | 0.803 | 0.891 | 0.844 | 64 |
| disgust | 0.547 | 0.906 | 0.682 | 32 |
| fear | 0.804 | 0.641 | 0.713 | 64 |
| happy | 1.000 | 0.734 | 0.847 | 64 |
| neutral | 0.941 | 0.500 | 0.653 | 32 |
| sad | 0.617 | 0.781 | 0.690 | 64 |

Confusion matrix (rows = true, cols = predicted):

| true \ pred | angry | disgust | fear | happy | neutral | sad |
| --- | --- | --- | --- | --- | --- | --- |
| angry | 57 | 0 | 1 | 0 | 1 | 5 |
| disgust | 0 | 29 | 1 | 0 | 0 | 2 |
| fear | 7 | 5 | 41 | 0 | 0 | 11 |
| happy | 0 | 13 | 0 | 47 | 0 | 4 |
| neutral | 5 | 0 | 2 | 0 | 16 | 9 |
| sad | 2 | 6 | 6 | 0 | 0 | 50 |

