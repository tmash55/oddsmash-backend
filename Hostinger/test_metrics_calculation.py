#!/usr/bin/env python3
"""
Test script to verify fair odds and value calculations in OddsBlaze ingestor
"""

import sys
import os
sys.path.append(os.path.dirname(__file__))

from ingestor_nfl_oddsblaze import compute_side_metrics

def test_compute_side_metrics():
    """Test the compute_side_metrics function with sample data."""
    
    # Sample books data structure like we'd have in the ingestor
    books = {
        "draftkings": {
            "over": {"price": -110, "line": 250.5},
            "under": {"price": -110, "line": 250.5}
        },
        "fanduel": {
            "over": {"price": -105, "line": 250.5},
            "under": {"price": -115, "line": 250.5}
        },
        "betmgm": {
            "over": {"price": -108, "line": 250.5},
            "under": {"price": -112, "line": 250.5}
        }
    }
    
    print("Testing compute_side_metrics with sample over/under data:")
    print("Books:", books)
    print()
    
    metrics = compute_side_metrics(books, "over", "under")
    
    print("Calculated metrics:")
    for side, data in metrics.items():
        print(f"\n{side.upper()}:")
        for key, value in data.items():
            print(f"  {key}: {value}")
    
    # Test yes/no market (like anytime touchdown)
    yes_no_books = {
        "draftkings": {
            "yes": {"price": 450, "line": None}  # +450
        },
        "fanduel": {
            "yes": {"price": 500, "line": None}  # +500
        },
        "betmgm": {
            "yes": {"price": 425, "line": None}  # +425
        }
    }
    
    print("\n" + "="*50)
    print("Testing compute_side_metrics with anytime TD yes/no data:")
    print("Books:", yes_no_books)
    print()
    
    # For yes/no, we typically only have one side
    # Let's simulate having both sides
    yes_no_books_complete = {
        "draftkings": {
            "yes": {"price": 450, "line": None},
            "no": {"price": -650, "line": None}
        },
        "fanduel": {
            "yes": {"price": 500, "line": None},
            "no": {"price": -700, "line": None}
        }
    }
    
    yes_no_metrics = compute_side_metrics(yes_no_books_complete, "yes", "no")
    
    print("Calculated yes/no metrics:")
    for side, data in yes_no_metrics.items():
        print(f"\n{side.upper()}:")
        for key, value in data.items():
            print(f"  {key}: {value}")

if __name__ == "__main__":
    test_compute_side_metrics()





