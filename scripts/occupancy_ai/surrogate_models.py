"""Occupancy-aware deep learning EnergyPlus surrogate architectures.

Clean-room port of the causal Temporal Convolutional Network (TCN), 1D ResNet,
and Transformer encoder sequence surrogates plus ensemble uncertainty estimation
from the same-owner ``GSSCanada`` repository. Predicts 24-hour
``(heating, cooling, equipment)`` responses from a 192-hour dynamic history
and static building traits.
"""

from __future__ import annotations

import argparse
from typing import Sequence

import torch
import torch.nn as nn
import torch.nn.functional as F

WINDOW_HOURS: int = 192
OUTPUT_HOURS: int = 24
N_TARGETS: int = 3


class TCNBlock(nn.Module):
    """Causal dilated 1D convolutional residual block."""

    def __init__(self, channels: int, dilation: int) -> None:
        """Initialize a causal residual block with fixed channel width.

        Args:
            channels: Hidden feature width across time steps.
            dilation: Exponential dilation factor for the causal 1D convolution.
        """
        super().__init__()
        self.dil = dilation
        self.ln = nn.LayerNorm(channels)
        self.conv1 = nn.Conv1d(channels, channels, 3, dilation=dilation)
        self.conv2 = nn.Conv1d(channels, channels, 1)
        self.act = nn.GELU()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Apply causal dilated convolutions over ``[B, T, C]``.

        Args:
            x: Input sequence tensor of shape ``[B, T, C]``.

        Returns:
            Residual output tensor of shape ``[B, T, C]``.
        """
        h = self.ln(x).transpose(1, 2)
        h = F.pad(h, (2 * self.dil, 0))
        h = self.conv2(self.act(self.conv1(h)))
        return x + h.transpose(1, 2)


class OccupancyTCNSurrogate(nn.Module):
    """Causal dilated TCN surrogate emitting ``[B, 24, 3]`` end-use loads."""

    def __init__(
        self,
        n_dyn: int,
        n_static: int,
        width: int = 64,
        n_blocks: int = 8,
    ) -> None:
        """Initialize the TCN surrogate.

        Args:
            n_dyn: Number of dynamic hourly input channels.
            n_static: Number of static building and household features.
            width: Latent channel dimension.
            n_blocks: Number of causal residual blocks.
        """
        super().__init__()
        self.inp = nn.Linear(n_dyn, width)
        self.stat = nn.Linear(n_static, width)
        self.blocks = nn.ModuleList(
            [TCNBlock(width, 2 ** (i % 8)) for i in range(n_blocks)]
        )
        self.ln = nn.LayerNorm(width)
        self.head = nn.Linear(width, N_TARGETS)

    def forward(self, x: torch.Tensor, st: torch.Tensor) -> torch.Tensor:
        """Predict the final 24-hour energy channels.

        Args:
            x: Dynamic sequence tensor ``[B, T, n_dyn]`` (default ``T = 192``).
            st: Static feature tensor ``[B, n_static]``.

        Returns:
            Predicted energy tensor ``[B, 24, 3]``.

        Raises:
            ValueError: If ``x`` is not 3D or has fewer than ``OUTPUT_HOURS``
                steps.
        """
        if x.ndim != 3 or x.shape[1] < OUTPUT_HOURS:
            raise ValueError(
                f"Expected 3D input with T >= {OUTPUT_HOURS}, "
                f"got {tuple(x.shape)}"
            )
        h = self.inp(x) + self.stat(st)[:, None, :]
        for blk in self.blocks:
            h = blk(h)
        return self.head(self.ln(h[:, -OUTPUT_HOURS:]))


class OccupancyResNet1DSurrogate(nn.Module):
    """Non-dilated 1D ResNet surrogate with kernel-5 residual blocks."""

    def __init__(
        self,
        n_dyn: int,
        n_static: int,
        width: int = 64,
        n_blocks: int = 4,
    ) -> None:
        """Initialize the 1D ResNet surrogate.

        Args:
            n_dyn: Number of dynamic hourly input channels.
            n_static: Number of static building and household features.
            width: Latent channel dimension.
            n_blocks: Number of residual blocks.
        """
        super().__init__()
        self.inp = nn.Linear(n_dyn, width)
        self.stat = nn.Linear(n_static, width)
        self.norms = nn.ModuleList(
            [nn.LayerNorm(width) for _ in range(n_blocks)]
        )
        self.c1 = nn.ModuleList(
            [nn.Conv1d(width, width, 5, padding=2) for _ in range(n_blocks)]
        )
        self.c2 = nn.ModuleList(
            [nn.Conv1d(width, width, 5, padding=2) for _ in range(n_blocks)]
        )
        self.ln = nn.LayerNorm(width)
        self.head = nn.Linear(width, N_TARGETS)

    def forward(self, x: torch.Tensor, st: torch.Tensor) -> torch.Tensor:
        """Predict the final 24-hour energy channels.

        Args:
            x: Dynamic sequence tensor ``[B, T, n_dyn]``.
            st: Static feature tensor ``[B, n_static]``.

        Returns:
            Predicted energy tensor ``[B, 24, 3]``.

        Raises:
            ValueError: If ``x`` is not 3D or has fewer than ``OUTPUT_HOURS``
                steps.
        """
        if x.ndim != 3 or x.shape[1] < OUTPUT_HOURS:
            raise ValueError(
                f"Expected 3D input with T >= {OUTPUT_HOURS}, "
                f"got {tuple(x.shape)}"
            )
        h = self.inp(x) + self.stat(st)[:, None, :]
        for norm, conv1, conv2 in zip(self.norms, self.c1, self.c2):
            res = norm(h).transpose(1, 2)
            res = F.gelu(conv1(res))
            res = conv2(res).transpose(1, 2)
            h = h + res
        return self.head(self.ln(h[:, -OUTPUT_HOURS:]))


class OccupancyTransformerSurrogate(nn.Module):
    """Pre-norm Transformer encoder surrogate with static context token."""

    def __init__(
        self,
        n_dyn: int,
        n_static: int,
        width: int = 64,
        n_layers: int = 3,
        n_heads: int = 4,
        dropout: float = 0.1,
    ) -> None:
        """Initialize the Transformer surrogate.

        Args:
            n_dyn: Number of dynamic hourly input channels.
            n_static: Number of static building and household features.
            width: Model embedding width ``d_model``.
            n_layers: Number of Transformer encoder layers.
            n_heads: Number of attention heads per layer.
            dropout: Dropout probability inside encoder layers.
        """
        super().__init__()
        self.inp = nn.Linear(n_dyn, width)
        self.pos = nn.Parameter(torch.randn(WINDOW_HOURS, width) * 0.02)
        self.stat = nn.Linear(n_static, width)
        layer = nn.TransformerEncoderLayer(
            d_model=width,
            nhead=n_heads,
            dim_feedforward=4 * width,
            dropout=dropout,
            activation="gelu",
            batch_first=True,
            norm_first=True,
        )
        self.enc = nn.TransformerEncoder(
            layer,
            num_layers=n_layers,
            enable_nested_tensor=False,
        )
        self.ln = nn.LayerNorm(width)
        self.head = nn.Linear(width, N_TARGETS)

    def forward(self, x: torch.Tensor, st: torch.Tensor) -> torch.Tensor:
        """Predict the final 24-hour energy channels.

        Args:
            x: Dynamic sequence tensor ``[B, 192, n_dyn]``.
            st: Static feature tensor ``[B, n_static]``.

        Returns:
            Predicted energy tensor ``[B, 24, 3]``.

        Raises:
            ValueError: If ``x`` is not 3D or sequence length falls outside
                ``[OUTPUT_HOURS, WINDOW_HOURS]``.
        """
        if x.ndim != 3 or not (OUTPUT_HOURS <= x.shape[1] <= WINDOW_HOURS):
            raise ValueError(
                f"Expected 3D input with {OUTPUT_HOURS} <= T <= "
                f"{WINDOW_HOURS}, got {tuple(x.shape)}"
            )
        seq_len = x.shape[1]
        h = self.inp(x) + self.pos[:seq_len][None]
        h = torch.cat([self.stat(st)[:, None, :], h], dim=1)
        h = self.enc(h)
        return self.head(self.ln(h[:, -OUTPUT_HOURS:]))


class SurrogateEnsemble:
    """Wrapper aggregating predictions and uncertainty across ``M`` surrogates."""

    def __init__(self, models: Sequence[nn.Module]) -> None:
        """Initialize an ensemble over pre-built PyTorch surrogate models.

        Args:
            models: Non-empty sequence of surrogate ``nn.Module`` instances.

        Raises:
            ValueError: If ``models`` is empty.
        """
        if not models:
            raise ValueError("SurrogateEnsemble requires at least one model")
        self.models = list(models)

    def predict_with_uncertainty(
        self,
        x: torch.Tensor,
        st: torch.Tensor,
        lambda_u: float = 0.5,
    ) -> dict[str, torch.Tensor]:
        """Compute member predictions, mean, std, and lower confidence bound.

        Uses population standard deviation (``unbiased=False``) across
        ensemble members and restores each member's prior ``training`` mode
        after evaluation.

        Args:
            x: Dynamic sequence tensor ``[B, T, n_dyn]``.
            st: Static feature tensor ``[B, n_static]``.
            lambda_u: Uncertainty penalty multiplier for ``mean - lambda_u * std``.

        Returns:
            Dictionary with ``members`` ``[B, M, 24, 3]``, ``mean``, ``std``,
            and ``lcb`` tensors of shape ``[B, 24, 3]``.
        """
        preds: list[torch.Tensor] = []
        with torch.no_grad():
            for model in self.models:
                was_training = model.training
                model.eval()
                try:
                    preds.append(model(x, st))
                finally:
                    model.train(was_training)
        stacked = torch.stack(preds, dim=1)
        mean = stacked.mean(dim=1)
        std = stacked.std(dim=1, unbiased=False)
        lcb = mean - float(lambda_u) * std
        return {
            "members": stacked,
            "mean": mean,
            "std": std,
            "lcb": lcb,
        }


def build_surrogate_model(
    family: str,
    n_dyn: int,
    n_static: int,
    width: int = 64,
    n_layers: int = 8,
) -> nn.Module:
    """Instantiate a surrogate model by architecture family name.

    Args:
        family: Architecture name (``"tcn"``, ``"resnet1d"``, or ``"transformer"``).
        n_dyn: Number of dynamic hourly input channels.
        n_static: Number of static input features.
        width: Hidden dimension width.
        n_layers: Block or encoder layer count.

    Returns:
        Instantiated PyTorch ``nn.Module``.

    Raises:
        ValueError: If ``family`` is unknown.
    """
    key = family.strip().lower()
    if key == "tcn":
        return OccupancyTCNSurrogate(n_dyn, n_static, width=width, n_blocks=n_layers)
    if key == "resnet1d":
        return OccupancyResNet1DSurrogate(
            n_dyn, n_static, width=width, n_blocks=n_layers
        )
    if key == "transformer":
        return OccupancyTransformerSurrogate(
            n_dyn, n_static, width=width, n_layers=n_layers
        )
    raise ValueError(f"Unsupported surrogate family: {family!r}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run deterministic synthetic ensemble forward pass and causality check."""
    parser = argparse.ArgumentParser(
        description="Verify occupancy-aware PyTorch surrogate architectures."
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run forward pass and TCN causality verification on synthetic tensors.",
    )
    args = parser.parse_args(argv)
    if not args.demo:
        parser.print_help()
        return 0

    torch.manual_seed(7)
    x = torch.randn(4, WINDOW_HOURS, 10)
    st = torch.randn(4, 8)
    models = [
        build_surrogate_model("tcn", 10, 8, width=32, n_layers=8),
        build_surrogate_model("resnet1d", 10, 8, width=32, n_layers=4),
        build_surrogate_model("transformer", 10, 8, width=32, n_layers=2),
    ]
    ensemble = SurrogateEnsemble(models)
    out = ensemble.predict_with_uncertainty(x, st, lambda_u=0.5)

    tcn = models[0]
    tcn.eval()
    x_perturbed = x.clone()
    x_perturbed[:, 180:, :] += 5.0
    with torch.no_grad():
        y_orig = tcn(x, st)[:, :12, :]
        y_pert = tcn(x_perturbed, st)[:, :12, :]
    causality_err = float((y_orig - y_pert).abs().max().item())
    params = sum(sum(p.numel() for p in m.parameters()) for m in models)
    print(
        f"[OK] ensemble_members={out['members'].shape} "
        f"mean_shape={out['mean'].shape} total_params={params} "
        f"tcn_causality_diff={causality_err:.2e}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
