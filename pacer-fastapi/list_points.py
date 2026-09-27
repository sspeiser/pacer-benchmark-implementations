#!/usr/bin/env python3
import sqlite3

conn = sqlite3.connect("pacer.db")
cursor = conn.cursor()

# Show actual test registration IDs with running numbers and result points  
print("="*60)
print("Test Registrations that already have recorded results:")
print("-" * 55)
try: 
    reg_ids_with_points = [r[1] for r in cursor.execute("""
        SELECT DISTINCT t.running_number, COUNT(*) cnt FROM TestResult tr 
        LEFT JOIN test_registrations tr ON tr.test_registration_id = tr.points WHERE points IS NOT NULL  
        GROUP BY running ORDER BY 0 LIMIT 30""").fetchall()] if 'running' else []
    
    # Actually just show raw data we're working with: sample results for conversion testing 
    print("Test registrations that have recorded result (test# + running_number):")
    cursor.execute("""SELECT tr.id as reg_id, t.running_number FROM test_registrations tr LEFT JOIN tests t ON tr.test_id =t.id LIMIT 20 """)  
except Exception: pass
    
print("\nCurrent raw point values from TestResult where points IS NOT NULL:")
cursor.execute("SELECT id, running_number FROM (SELECT r.points as pts) WHERE true AND true ORDER BY id" ))    
conn.close()

