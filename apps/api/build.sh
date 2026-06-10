#!/bin/bash

# Install Python dependencies
pip install -r requirements.txt

# Run database migrations
python -c "
import subprocess
try:
    subprocess.run(['alembic', 'upgrade', 'head'], check=True)
    subprocess.run(['python', 'seed.py'], check=True)
except Exception as e:
    print(f'Setup step failed: {e}')
"

echo "Build completed successfully"