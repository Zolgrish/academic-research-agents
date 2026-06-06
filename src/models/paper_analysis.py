# src/models/paper_analysis.py
from pydantic import BaseModel, Field
from typing import List, Optional


class PaperMetadata(BaseModel):
    """Basic metadata extracted from paper"""
    title: str = Field(..., description="Full title of the paper")
    authors: List[str] = Field(..., description="List of author names (first 5)")
    year: int = Field(..., description="Publication year")
    venue: str = Field(..., description="Conference/journal name (e.g., NeurIPS 2020, arXiv)")


class ResearchProblem(BaseModel):
    """The core problem the paper addresses"""
    problem_statement: str = Field(
        ..., 
        description="What problem does this paper solve? (2-3 sentences)",
        min_length=50,
        max_length=500
    )
    motivation: str = Field(
        ..., 
        description="Why is this problem important? (1-2 sentences)",
        min_length=30,
        max_length=300
    )


class Methodology(BaseModel):
    """Technical approach and methods used"""
    core_method: str = Field(
        ..., 
        description="Main method/approach name (e.g., 'Retrieval-Augmented Generation')",
        max_length=100
    )
    key_components: List[str] = Field(
        ..., 
        description="List of 3-5 key technical components or techniques",
        min_items=2,
        max_items=6
    )
    technical_details: str = Field(
        ..., 
        description="Brief technical description (3-4 sentences, avoid heavy math)",
        min_length=80,
        max_length=600
    )


class ExperimentalSetup(BaseModel):
    """Datasets and evaluation setup"""
    datasets: List[str] = Field(
        default_factory=list,
        description="List of datasets used (e.g., 'Natural Questions', 'TriviaQA')",
        max_items=10
    )
    baselines: List[str] = Field(
        default_factory=list,
        description="List of baseline models compared against",
        max_items=10
    )
    evaluation_metrics: List[str] = Field(
        default_factory=list,
        description="Metrics used for evaluation (e.g., 'Exact Match', 'F1', 'BLEU')",
        max_items=10
    )


class KeyFindings(BaseModel):
    """Main results and conclusions"""
    main_results: str = Field(
        ..., 
        description="Key quantitative results (2-3 sentences with numbers if available)",
        min_length=50,
        max_length=500
    )
    conclusions: str = Field(
        ..., 
        description="Main conclusions drawn by authors (2-3 sentences)",
        min_length=50,
        max_length=500
    )


class CriticalAnalysis(BaseModel):
    """Your critical assessment of the paper"""
    strengths: List[str] = Field(
        ..., 
        description="2-3 main strengths of the paper",
        min_items=2,
        max_items=4
    )
    limitations: List[str] = Field(
        ..., 
        description="2-3 limitations or weaknesses",
        min_items=2,
        max_items=4
    )
    potential_applications: List[str] = Field(
        ..., 
        description="2-3 potential real-world applications",
        min_items=2,
        max_items=4
    )


class PaperAnalysis(BaseModel):
    """
    Complete structured analysis of an academic paper.
    This is the final output schema that Qwen 3.5 9B must follow.
    """
    metadata: PaperMetadata
    research_problem: ResearchProblem
    methodology: Methodology
    experimental_setup: ExperimentalSetup
    key_findings: KeyFindings
    critical_analysis: CriticalAnalysis
    
    # Relevance scoring
    relevance_score: int = Field(
        ..., 
        description="Relevance to research topic (1-10 scale)",
        ge=1,
        le=10
    )
    novelty_score: int = Field(
        ..., 
        description="Novelty of the approach (1-10 scale)",
        ge=1,
        le=10
    )
    
    # Summary for quick reference
    one_sentence_summary: str = Field(
        ..., 
        description="One-sentence summary of the paper (max 50 words)",
        max_length=300
    )
    
    # Citation info
    citation_key: str = Field(
        ..., 
        description="Citation key for references (e.g., 'lewis2020rag')",
        pattern=r"^[a-z]+\d{4}[a-z]*$"
    )


# Example output for few-shot prompting
EXAMPLE_ANALYSIS = {
    "metadata": {
        "title": "Attention Is All You Need",
        "authors": ["Ashish Vaswani", "Noam Shazeer", "Niki Parmar", "Jakob Uszkoreit", "Llion Jones"],
        "year": 2017,
        "venue": "NeurIPS 2017"
    },
    "research_problem": {
        "problem_statement": "Traditional sequence transduction models are based on complex recurrent or convolutional neural networks. The best performing models also connect the encoder and decoder through an attention mechanism. This work proposes a new simple network architecture, the Transformer, based solely on attention mechanisms.",
        "motivation": "Recurrent models typically factor computation along the symbol positions of the input and output sequences, which precludes parallelization within training examples and becomes critical at longer sequence lengths."
    },
    "methodology": {
        "core_method": "Transformer",
        "key_components": ["Multi-head self-attention", "Position-wise feed-forward networks", "Positional encoding", "Encoder-decoder architecture"],
        "technical_details": "The Transformer uses stacked self-attention and point-wise, fully connected layers for both the encoder and decoder. It replaces recurrence entirely with self-attention, drawing global dependencies between input and output."
    },
    "experimental_setup": {
        "datasets": ["WMT 2014 English-to-German", "WMT 2014 English-to-French"],
        "baselines": ["GNMT+RL", "ConvS2S", "LSTM"],
        "evaluation_metrics": ["BLEU"]
    },
    "key_findings": {
        "main_results": "The Transformer achieves 28.4 BLEU on WMT 2014 English-to-German, improving over the existing best results by over 2 BLEU. On English-to-French, it establishes a new state-of-the-art BLEU score of 41.0.",
        "conclusions": "The Transformer is the first sequence transduction model based entirely on attention, replacing the recurrent layers most commonly used in encoder-decoder architectures with multi-headed self-attention."
    },
    "critical_analysis": {
        "strengths": [
            "Enables parallelization, significantly reducing training time",
            "Captures long-range dependencies effectively through self-attention",
            "Achieves state-of-the-art results on machine translation benchmarks"
        ],
        "limitations": [
            "Quadratic complexity with sequence length limits scalability",
            "Positional encoding may not fully capture sequential information",
            "Requires large amounts of training data"
        ],
        "potential_applications": [
            "Machine translation",
            "Text summarization",
            "Question answering systems"
        ]
    },
    "relevance_score": 10,
    "novelty_score": 10,
    "one_sentence_summary": "Introduces the Transformer architecture based entirely on attention mechanisms, achieving state-of-the-art results on machine translation while enabling parallelization.",
    "citation_key": "vaswani2017transformer"
}