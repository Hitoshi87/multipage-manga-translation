"""RF-DETR runs in its own interpreter. A job directory belongs to one page."""
import os
import sys
import time


def main(weights):
    # The parent limits Tesseract to one thread. It must not serialize Torch too.
    threads = min(4, os.cpu_count() or 1)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1", MPLCONFIGDIR=os.getcwd(),
                      OMP_THREAD_LIMIT=str(threads), OMP_NUM_THREADS=str(threads))
    import numpy as np
    import torch
    from rfdetr.config import RFDETRSeg2XLargeConfig
    from rfdetr.models.lwdetr import build_model_from_config
    from safetensors.torch import load_file

    torch.set_num_threads(threads)
    config = RFDETRSeg2XLargeConfig(resolution=1920, positional_encoding_size=160,
                                    num_classes=4, num_select=160, pretrain_weights=None, device="cpu")
    model = build_model_from_config(config)
    model.load_state_dict(load_file(weights), strict=True)
    model.eval()

    @torch.inference_mode()
    def infer(job):
        started = time.monotonic()
        canvas = np.load(os.path.join(job, 'image.npy'), allow_pickle=False)
        pixels = canvas.astype(np.float32) / 255.
        pixels -= (.485, .456, .406)
        pixels /= (.229, .224, .225)
        pred = model(torch.from_numpy(pixels).permute(2, 0, 1)[None])
        scores, indices = pred["pred_logits"].sigmoid().flatten().topk(160)
        labels = indices % 5
        keep = scores > torch.tensor([.25, .30, .50, .40, 1.])[labels]
        # Forward a narrow set of weaker text masks for title review. The
        # parent checks the unpadded page height and actual contours.
        _, cy, w, h = pred["pred_boxes"][0, indices // 5].unbind(-1)
        keep |= (labels == 0) & (scores >= .18) & (cy < .08) & (w >= 3*h)
        ids = indices[keep] // 5
        partial = os.path.join(job, 'pending.npz')
        np.savez(partial, labels=labels[keep].numpy(), scores=scores[keep].numpy(),
                 boxes=pred["pred_boxes"][0, ids].numpy(), forward=time.monotonic()-started,
                 masks=pred["pred_masks"][0, ids].numpy().astype(np.float16))
        os.replace(partial, os.path.join(job, 'detections.npz'))

    for line in sys.stdin:
        job = line.strip()
        if not job.isalnum():
            raise ValueError('Invalid HighRes job')
        infer(job)


if __name__ == "__main__":
    main(*sys.argv[1:])
