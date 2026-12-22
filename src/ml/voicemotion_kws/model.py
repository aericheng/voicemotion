"""DS-CNN keyword spotting model.

Architecture (proposal §2.3 / SDD §9.3, Option A in kws_benchmarks.md §5):

  Input  [batch, 40, 49, 1]
    Conv2D(32, 10×4, stride 2×2) + BN + ReLU     → [batch, 20, 25, 32]
    ×n  DepthwiseConv(3×3) + PointwiseConv(32)
        + BN + ReLU + Dropout                     → [batch, 20, 25, 32]
    GlobalAveragePooling                           → [batch, 32]
    Dropout
    Dense(6, activation='softmax')                → [batch, 6]  probabilities

build_ds_cnn(n_ds_blocks=4)  → 7,366 params, 3.28 M MACC, 20.3 KiB tflite  (firmware target — measured)
build_ds_cnn(n_ds_blocks=2)  → ~4,300 params, ~2.0 M MACC                  (auto-selected when train_items < 500 total)

Note: channels reduced 64→32 (2026-05-04, Option A) to drop MACC from 10.66M → 3.28M
and PM32F407 latency from 169.6 ms → 69.7 ms. See docs/06_firmware/kws_benchmarks.md
for the full benchmark log; row #2 has the numbers above (the latency is a cloud
estimate, not measured on the board).
"""
from __future__ import annotations

import tensorflow as tf
from tensorflow import keras
from tensorflow.keras import layers

from .config import FEATURE_SHAPE, NUM_CLASSES


def build_ds_cnn(
    input_shape: tuple = FEATURE_SHAPE,
    n_classes: int = NUM_CLASSES,
    n_ds_blocks: int = 4,
    dropout_rate: float = 0.25,
    l2: float = 1e-4,
) -> keras.Model:
    """Return the DS-CNN model (uncompiled).

    Args:
        input_shape:  (n_mfcc, n_frames, 1) — default (40, 49, 1)
        n_classes:    number of output classes — default 6
        n_ds_blocks:  number of DS conv blocks.
                      Use 4 for ≥300 samples/class, 2 for smaller datasets.
        dropout_rate: dropout applied after each DS block and before the head.
                      Higher values (0.4–0.5) help with very small datasets.
        l2:           L2 regularisation weight
    """
    reg = keras.regularizers.l2(l2)
    inp = keras.Input(shape=input_shape, name="mfcc_input")

    # ── Initial standard conv block ───────────────────────────────────────
    x = layers.Conv2D(
        32, (10, 4), strides=(2, 2), padding="same",
        use_bias=False, kernel_regularizer=reg, name="conv1",
    )(inp)
    x = layers.BatchNormalization(name="bn1")(x)
    x = layers.ReLU(name="relu1")(x)

    # ── DS blocks ─────────────────────────────────────────────────────────
    for i in range(1, n_ds_blocks + 1):
        x = _ds_block(x, filters=32, reg=reg, name=f"ds{i}")
        if dropout_rate > 0:
            x = layers.Dropout(dropout_rate, name=f"drop{i}")(x)

    # ── Classifier head ───────────────────────────────────────────────────
    x = layers.GlobalAveragePooling2D(name="gap")(x)
    if dropout_rate > 0:
        x = layers.Dropout(dropout_rate, name="drop_head")(x)
    # Softmax output so TFLite produces [0,1] probabilities directly (SDD §6.3)
    x = layers.Dense(
        n_classes, activation="softmax",
        kernel_regularizer=reg, name="output",
    )(x)

    return keras.Model(inputs=inp, outputs=x, name=f"ds_cnn_{n_ds_blocks}blk")


def _ds_block(
    x: tf.Tensor,
    filters: int,
    reg: keras.regularizers.Regularizer,
    name: str,
) -> tf.Tensor:
    """Depthwise-separable conv block: DWConv(3×3) → PWConv(1×1) → BN → ReLU."""
    x = layers.DepthwiseConv2D(
        (3, 3), padding="same", use_bias=False,
        depthwise_regularizer=reg, name=f"{name}_dw",
    )(x)
    x = layers.Conv2D(
        filters, (1, 1), padding="same", use_bias=False,
        kernel_regularizer=reg, name=f"{name}_pw",
    )(x)
    x = layers.BatchNormalization(name=f"{name}_bn")(x)
    x = layers.ReLU(name=f"{name}_relu")(x)
    return x
