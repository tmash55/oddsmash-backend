#!/usr/bin/env python3
"""
Test script to demonstrate the new best odds logic for over/under markets
"""

def test_best_odds_logic():
    """Test the improved best odds logic with Josh Allen example."""
    
    # Josh Allen Passing Yards example from user
    josh_allen_books = {
        "draftkings": {
            "over": {"price": -115, "line": 235.5},
            "under": {"price": -105, "line": 235.5}
        },
        "fanduel": {
            "over": {"price": -105, "line": 236.5},
            "under": {"price": -110, "line": 236.5}
        },
        "betmgm": {
            "over": {"price": -110, "line": 235.5},
            "under": {"price": -105, "line": 235.5}
        }
    }
    
    print("🏈 Josh Allen Passing Yards Example:")
    print("\nBooks:")
    for book, data in josh_allen_books.items():
        over = data["over"]
        under = data["under"]
        print(f"  {book:12}: Over {over['line']} {over['price']:+4d} | Under {under['line']} {under['price']:+4d}")
    
    # Test OVER logic: Lower line wins, then better odds
    over_candidates = []
    for book, data in josh_allen_books.items():
        over_candidates.append({
            "book": book,
            "price": data["over"]["price"],
            "line": data["over"]["line"]
        })
    
    # Sort by line (ascending), then price (descending for better odds)
    best_over = min(over_candidates, key=lambda x: (x["line"], -x["price"]))
    
    print(f"\n✅ BEST OVER: {best_over['book']} at {best_over['line']} {best_over['price']:+d}")
    print(f"   Logic: Lowest line (235.5) with best odds (-110)")
    
    # Test UNDER logic: Higher line wins, then better odds
    under_candidates = []
    for book, data in josh_allen_books.items():
        under_candidates.append({
            "book": book,
            "price": data["under"]["price"],
            "line": data["under"]["line"]
        })
    
    # Sort by line (descending), then price (descending for better odds)
    best_under = max(under_candidates, key=lambda x: (x["line"], x["price"]))
    
    print(f"✅ BEST UNDER: {best_under['book']} at {best_under['line']} {best_under['price']:+d}")
    print(f"   Logic: Highest line (236.5) with best odds (-110)")
    
    # Test tie scenario
    print("\n" + "="*50)
    print("🎯 Tie Scenario Test:")
    
    tie_books = {
        "draftkings": {
            "over": {"price": -110, "line": 240.5}
        },
        "fanduel": {
            "over": {"price": -110, "line": 240.5}
        },
        "betmgm": {
            "over": {"price": -115, "line": 240.5}
        }
    }
    
    print("\nBooks:")
    for book, data in tie_books.items():
        over = data["over"]
        print(f"  {book:12}: Over {over['line']} {over['price']:+4d}")
    
    # Find best line + price
    over_candidates = []
    for book, data in tie_books.items():
        over_candidates.append({
            "book": book,
            "price": data["over"]["price"],
            "line": data["over"]["line"]
        })
    
    best_candidate = min(over_candidates, key=lambda x: (x["line"], -x["price"]))
    best_line = best_candidate["line"]
    best_price = best_candidate["price"]
    
    # Find all books with same best line + price
    tied_books = [c["book"] for c in over_candidates 
                  if c["line"] == best_line and c["price"] == best_price]
    
    result_book = ", ".join(sorted(tied_books)) if len(tied_books) > 1 else tied_books[0]
    
    print(f"\n✅ BEST OVER: {result_book} at {best_line} {best_price:+d}")
    print(f"   Logic: Same line (240.5) and best odds (-110), so comma-separated")

if __name__ == "__main__":
    test_best_odds_logic()





