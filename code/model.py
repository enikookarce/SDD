"""
GNN Model for SDD simulation.
Implements the Graph Attention Network (GAT) architecture described in the paper.
"""

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch_geometric.nn import GATConv, global_mean_pool, BatchNorm
from torch_geometric.data import Data
from typing import Optional, Tuple
from config import GNN_CONFIG


class GATBlock(nn.Module):
    """Single GAT layer with batch normalization and residual connection."""
    
    def __init__(self, in_dim: int, out_dim: int, heads: int = 4, 
                 dropout: float = 0.3, use_batch_norm: bool = True,
                 use_residual: bool = True, activation: str = "relu"):
        super().__init__()
        
        self.gat = GATConv(in_dim, out_dim // heads, heads=heads, 
                           dropout=dropout, add_self_loops=True)
        self.use_batch_norm = use_batch_norm
        self.use_residual = use_residual
        
        if use_batch_norm:
            self.bn = BatchNorm(out_dim)
        
        # Residual projection if dimensions don't match
        if use_residual and in_dim != out_dim:
            self.residual_proj = nn.Linear(in_dim, out_dim)
        else:
            self.residual_proj = None
        
        if activation == "relu":
            self.act = nn.ReLU()
        elif activation == "elu":
            self.act = nn.ELU()
        elif activation == "leaky_relu":
            self.act = nn.LeakyReLU(0.2)
        else:
            self.act = nn.ReLU()
        
        self.dropout = nn.Dropout(dropout)
    
    def forward(self, x: torch.Tensor, edge_index: torch.Tensor) -> torch.Tensor:
        residual = x
        
        out = self.gat(x, edge_index)
        out = self.act(out)
        
        if self.use_batch_norm:
            out = self.bn(out)
        
        out = self.dropout(out)
        
        if self.use_residual:
            if self.residual_proj is not None:
                residual = self.residual_proj(residual)
            out = out + residual
        
        return out


class SDDGNN(nn.Module):
    """
    SDD Graph Neural Network for deadlock detection.
    
    Architecture (matching paper):
    - Input: Node features (one-hot types) + optional global features
    - 4 GAT layers with ReLU, BatchNorm, residual connections
    - Global mean pooling
    - MLP classifier with sigmoid output
    - Dropout and L2 regularization
    """
    
    def __init__(self, 
                 node_feature_dim: int,
                 num_layers: int = 4,
                 hidden_dim: int = 256,
                 heads: int = 4,
                 dropout: float = 0.3,
                 use_batch_norm: bool = True,
                 use_residual: bool = True,
                 activation: str = "relu",
                 global_feature_dim: int = 0):
        super().__init__()
        
        self.num_layers = num_layers
        self.hidden_dim = hidden_dim
        self.global_feature_dim = global_feature_dim
        
        # Input projection if needed
        self.input_proj = nn.Linear(node_feature_dim, hidden_dim)
        
        # GAT layers
        self.gat_layers = nn.ModuleList()
        for i in range(num_layers):
            self.gat_layers.append(GATBlock(
                in_dim=hidden_dim,
                out_dim=hidden_dim,
                heads=heads,
                dropout=dropout,
                use_batch_norm=use_batch_norm,
                use_residual=use_residual,
                activation=activation
            ))
        
        # Global pooling
        self.pooling = global_mean_pool
        
        # Classifier head
        classifier_input_dim = hidden_dim + global_feature_dim
        self.classifier = nn.Sequential(
            nn.Linear(classifier_input_dim, hidden_dim // 2),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim // 2, hidden_dim // 4),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim // 4, 1),
            nn.Sigmoid()
        )
        
        # Initialize weights
        self._init_weights()
    
    def _init_weights(self):
        for m in self.modules():
            if isinstance(m, nn.Linear):
                nn.init.xavier_uniform_(m.weight)
                if m.bias is not None:
                    nn.init.zeros_(m.bias)
    
    def forward(self, data: Data) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Forward pass.
        
        Args:
            data: PyG Data object with x, edge_index, batch, global_features
            
        Returns:
            - out: Predictions (batch_size, 1)
            - embeddings: Graph embeddings before classifier (batch_size, hidden_dim)
        """
        x, edge_index, batch = data.x, data.edge_index, data.batch
        
        # Handle global features if present
        global_feat = None
        if hasattr(data, 'global_features') and data.global_features is not None:
            global_feat = data.global_features
        
        # Input projection
        x = self.input_proj(x)
        x = F.relu(x)
        
        # GAT layers
        for gat_layer in self.gat_layers:
            x = gat_layer(x, edge_index)
        
        # Global pooling
        graph_emb = self.pooling(x, batch)
        
        # Concatenate global features if available
        if global_feat is not None:
            if global_feat.dim() == 1:
                global_feat = global_feat.unsqueeze(0)
            # Ensure global_feat matches batch size
            if global_feat.size(0) != graph_emb.size(0):
                global_feat = global_feat.expand(graph_emb.size(0), -1)
            combined = torch.cat([graph_emb, global_feat], dim=1)
        else:
            combined = graph_emb
        
        # Classification
        out = self.classifier(combined)
        
        return out, graph_emb
    
    def get_embeddings(self, data: Data) -> torch.Tensor:
        """Get graph embeddings without classification head."""
        with torch.no_grad():
            _, emb = self.forward(data)
        return emb


class SDDGNNWithEdgeFeatures(nn.Module):
    """
    Extended GNN that uses edge features (edge_attr) in message passing.
    """
    
    def __init__(self,
                 node_feature_dim: int,
                 edge_feature_dim: int,
                 num_layers: int = 4,
                 hidden_dim: int = 256,
                 heads: int = 4,
                 dropout: float = 0.3,
                 use_batch_norm: bool = True,
                 use_residual: bool = True,
                 global_feature_dim: int = 0):
        super().__init__()
        
        # We'll use a custom GAT that incorporates edge features
        # For simplicity, concatenate edge features to node features during message passing
        self.edge_encoder = nn.Linear(edge_feature_dim, hidden_dim)
        self.node_encoder = nn.Linear(node_feature_dim, hidden_dim)
        
        # Standard GAT layers (without edge features for now)
        self.gat_layers = nn.ModuleList([
            GATBlock(hidden_dim, hidden_dim, heads, dropout, use_batch_norm, use_residual)
            for _ in range(num_layers)
        ])
        
        self.pooling = global_mean_pool
        
        classifier_input_dim = hidden_dim + global_feature_dim
        self.classifier = nn.Sequential(
            nn.Linear(classifier_input_dim, hidden_dim // 2),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim // 2, hidden_dim // 4),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim // 4, 1),
            nn.Sigmoid()
        )
    
    def forward(self, data: Data) -> Tuple[torch.Tensor, torch.Tensor]:
        x, edge_index, edge_attr, batch = data.x, data.edge_index, data.edge_attr, data.batch
        
        global_feat = None
        if hasattr(data, 'global_features') and data.global_features is not None:
            global_feat = data.global_features
        
        # Encode node features
        x = self.node_encoder(x)
        x = F.relu(x)
        
        # GAT layers
        for gat_layer in self.gat_layers:
            x = gat_layer(x, edge_index)
        
        # Global pooling
        graph_emb = self.pooling(x, batch)
        
        if global_feat is not None:
            if global_feat.dim() == 1:
                global_feat = global_feat.unsqueeze(0)
            if global_feat.size(0) != graph_emb.size(0):
                global_feat = global_feat.expand(graph_emb.size(0), -1)
            combined = torch.cat([graph_emb, global_feat], dim=1)
        else:
            combined = graph_emb
        
        out = self.classifier(combined)
        return out, graph_emb


def create_model(node_feature_dim: int, global_feature_dim: int = 0, 
                 config: dict = None) -> SDDGNN:
    """Factory function to create model from config."""
    if config is None:
        config = GNN_CONFIG
    
    return SDDGNN(
        node_feature_dim=node_feature_dim,
        num_layers=config.get("num_layers", 4),
        hidden_dim=config.get("hidden_dim", 256),
        heads=config.get("heads", 4),
        dropout=config.get("dropout", 0.3),
        use_batch_norm=config.get("use_batch_norm", True),
        use_residual=config.get("use_residual", True),
        activation=config.get("activation", "relu"),
        global_feature_dim=global_feature_dim,
    )


if __name__ == "__main__":
    # Test model creation
    model = create_model(node_feature_dim=10, global_feature_dim=32)
    print(model)
    
    # Count parameters
    total_params = sum(p.numel() for p in model.parameters())
    trainable_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"Total parameters: {total_params:,}")
    print(f"Trainable parameters: {trainable_params:,}")
    
    # Test forward pass
    from torch_geometric.data import Data, Batch
    
    # Create dummy batch
    data_list = []
    for i in range(4):
        x = torch.randn(5, 10)
        edge_index = torch.randint(0, 5, (2, 8))
        y = torch.tensor([float(i % 2)])
        global_feat = torch.randn(1, 32)
        data_list.append(Data(x=x, edge_index=edge_index, y=y, global_features=global_feat))
    
    batch = Batch.from_data_list(data_list)
    out, emb = model(batch)
    print(f"Output shape: {out.shape}")
    print(f"Embedding shape: {emb.shape}")