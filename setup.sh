#!/bin/bash
# =============================================================================
# JobSpy Setup Script
# =============================================================================
# This script sets up the complete development environment including:
# - Python virtual environment
# - Python dependencies
# - System dependencies (pdflatex with German support)
#
# Usage: ./setup.sh [--no-system-deps] [--no-venv]
# =============================================================================

set -e  # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Parse arguments
INSTALL_SYSTEM_DEPS=true
CREATE_VENV=true

for arg in "$@"; do
    case $arg in
        --no-system-deps)
            INSTALL_SYSTEM_DEPS=false
            shift
            ;;
        --no-venv)
            CREATE_VENV=false
            shift
            ;;
        --help|-h)
            echo "Usage: ./setup.sh [OPTIONS]"
            echo ""
            echo "Options:"
            echo "  --no-system-deps  Skip system dependency installation (pdflatex)"
            echo "  --no-venv         Skip virtual environment creation"
            echo "  --help, -h        Show this help message"
            exit 0
            ;;
    esac
done

echo -e "${BLUE}==============================================================================${NC}"
echo -e "${BLUE}                        JobSpy Setup Script                                  ${NC}"
echo -e "${BLUE}==============================================================================${NC}"
echo ""

# Get the directory where the script is located
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# =============================================================================
# Detect OS
# =============================================================================
detect_os() {
    if [[ "$OSTYPE" == "linux-gnu"* ]]; then
        if command -v apt-get &> /dev/null; then
            echo "debian"
        elif command -v dnf &> /dev/null; then
            echo "fedora"
        elif command -v pacman &> /dev/null; then
            echo "arch"
        else
            echo "linux-unknown"
        fi
    elif [[ "$OSTYPE" == "darwin"* ]]; then
        echo "macos"
    else
        echo "unknown"
    fi
}

OS=$(detect_os)
echo -e "${BLUE}Detected OS:${NC} $OS"
echo ""

# =============================================================================
# Install System Dependencies (pdflatex with German support)
# =============================================================================
install_system_deps() {
    echo -e "${YELLOW}Installing system dependencies (pdflatex with German support)...${NC}"
    echo ""
    
    case $OS in
        debian)
            echo -e "${BLUE}Installing TeX Live packages via apt-get...${NC}"
            sudo apt-get update
            sudo apt-get install -y \
                texlive-latex-base \
                texlive-latex-extra \
                texlive-fonts-recommended \
                texlive-fonts-extra \
                texlive-lang-german \
                texlive-xetex \
                latexmk
            # texlive-fonts-extra includes fontawesome.sty
            ;;
        fedora)
            echo -e "${BLUE}Installing TeX Live packages via dnf...${NC}"
            sudo dnf install -y \
                texlive-scheme-medium \
                texlive-babel-german \
                texlive-collection-fontsrecommended
            ;;
        arch)
            echo -e "${BLUE}Installing TeX Live packages via pacman...${NC}"
            sudo pacman -S --noconfirm \
                texlive-core \
                texlive-latexextra \
                texlive-fontsextra \
                texlive-langeuropean
            ;;
        macos)
            if command -v brew &> /dev/null; then
                echo -e "${BLUE}Installing BasicTeX via Homebrew...${NC}"
                brew install --cask basictex
                
                # Update PATH for this session
                eval "$(/usr/libexec/path_helper)"
                export PATH="/Library/TeX/texbin:$PATH"
                
                echo -e "${BLUE}Installing additional LaTeX packages via tlmgr...${NC}"
                sudo tlmgr update --self
                sudo tlmgr install \
                    babel-german \
                    hyphen-german \
                    tgheros \
                    fontawesome \
                    tcolorbox \
                    environ \
                    trimspaces \
                    microtype \
                    collection-fontsrecommended
            else
                echo -e "${RED}Homebrew not found. Please install Homebrew first:${NC}"
                echo "  /bin/bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)\""
                echo ""
                echo -e "${YELLOW}Or install MacTeX manually from: https://www.tug.org/mactex/${NC}"
                return 1
            fi
            ;;
        *)
            echo -e "${RED}Unsupported OS for automatic system dependency installation.${NC}"
            echo ""
            echo "Please install LaTeX with German support manually:"
            echo "  - Ubuntu/Debian: sudo apt-get install texlive-latex-base texlive-latex-extra texlive-lang-german texlive-fonts-recommended"
            echo "  - Fedora: sudo dnf install texlive-scheme-medium texlive-babel-german"
            echo "  - macOS: brew install --cask mactex"
            echo "  - Windows: Install MiKTeX from https://miktex.org/download"
            return 1
            ;;
    esac
    
    echo ""
    echo -e "${GREEN}✓ System dependencies installed successfully!${NC}"
}

# =============================================================================
# Create and setup Python virtual environment
# =============================================================================
setup_python_venv() {
    echo -e "${YELLOW}Setting up Python virtual environment...${NC}"
    echo ""
    
    # Check if Python 3 is available
    if ! command -v python3 &> /dev/null; then
        echo -e "${RED}Python 3 is not installed. Please install Python 3.9 or higher.${NC}"
        return 1
    fi
    
    PYTHON_VERSION=$(python3 --version 2>&1 | cut -d' ' -f2)
    echo -e "${BLUE}Found Python:${NC} $PYTHON_VERSION"
    
    # Create virtual environment if it doesn't exist
    if [ ! -d ".venv" ]; then
        echo -e "${BLUE}Creating virtual environment...${NC}"
        python3 -m venv .venv
    else
        echo -e "${BLUE}Virtual environment already exists.${NC}"
    fi
    
    # Activate virtual environment
    echo -e "${BLUE}Activating virtual environment...${NC}"
    source .venv/bin/activate
    
    # Upgrade pip
    echo -e "${BLUE}Upgrading pip...${NC}"
    pip install --upgrade pip
    
    # Install Python dependencies
    echo -e "${BLUE}Installing Python dependencies from requirements.txt...${NC}"
    pip install -r requirements.txt
    
    echo ""
    echo -e "${GREEN}✓ Python environment setup complete!${NC}"
}

# =============================================================================
# Verify installation
# =============================================================================
verify_installation() {
    echo ""
    echo -e "${YELLOW}Verifying installation...${NC}"
    echo ""
    
    # Check pdflatex
    if command -v pdflatex &> /dev/null; then
        PDFLATEX_VERSION=$(pdflatex --version | head -1)
        echo -e "${GREEN}✓ pdflatex:${NC} $PDFLATEX_VERSION"
    else
        echo -e "${RED}✗ pdflatex not found${NC}"
    fi
    
    # Check Python packages
    if [ -f ".venv/bin/activate" ]; then
        source .venv/bin/activate
        echo -e "${GREEN}✓ Virtual environment:${NC} .venv"
        
        # Check key packages
        for pkg in flask requests beautifulsoup4 pandas openai; do
            if python -c "import ${pkg//-/_}" 2>/dev/null; then
                echo -e "${GREEN}✓ Python package:${NC} $pkg"
            else
                echo -e "${RED}✗ Python package missing:${NC} $pkg"
            fi
        done
    fi
    
    echo ""
}

# =============================================================================
# Main execution
# =============================================================================
main() {
    # Install system dependencies
    if [ "$INSTALL_SYSTEM_DEPS" = true ]; then
        install_system_deps || echo -e "${YELLOW}Warning: System dependency installation had issues.${NC}"
        echo ""
    else
        echo -e "${YELLOW}Skipping system dependency installation (--no-system-deps)${NC}"
        echo ""
    fi
    
    # Setup Python environment
    if [ "$CREATE_VENV" = true ]; then
        setup_python_venv || { echo -e "${RED}Python setup failed!${NC}"; exit 1; }
        echo ""
    else
        echo -e "${YELLOW}Skipping virtual environment setup (--no-venv)${NC}"
        echo ""
    fi
    
    # Verify installation
    verify_installation
    
    echo -e "${BLUE}==============================================================================${NC}"
    echo -e "${GREEN}                        Setup Complete!                                      ${NC}"
    echo -e "${BLUE}==============================================================================${NC}"
    echo ""
    echo "To activate the virtual environment, run:"
    echo -e "  ${BLUE}source .venv/bin/activate${NC}"
    echo ""
    echo "To start the application, run:"
    echo -e "  ${BLUE}python app.py${NC}"
    echo ""
}

main
