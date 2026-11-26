demo:      ## regenerate sources and run the whole graph
	python -m account_graph.pipeline demo
run:       ## rerun on the existing sources (keys stay stable)
	python -m account_graph.pipeline run
test:
	python -m pytest -q
console:   ## open the console on http://localhost:8000
	cd console && python -m http.server 8000
