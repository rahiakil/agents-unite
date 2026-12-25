MAIN = main
LATEX = pdflatex
BIBTEX = bibtex
ARXIV_ZIP = agents-unite-consensus-arxiv.zip

.PHONY: all pdf arxiv-zip release clean

# release = PDF + arXiv zip (always commit both after paper edits)
all: release

release: pdf arxiv-zip

pdf:
	$(LATEX) $(MAIN)
	$(BIBTEX) $(MAIN) || true
	$(LATEX) $(MAIN)
	$(LATEX) $(MAIN)

arxiv-zip: pdf
	bash package-arxiv.sh $(ARXIV_ZIP)

clean:
	rm -f $(MAIN).aux $(MAIN).blg $(MAIN).log $(MAIN).out $(MAIN).pdf $(ARXIV_ZIP)
	rm -f $(MAIN).bbl