import argparse
from pathlib import Path

from core.database import db
from utils.keywords import score
from utils.ocr import run_ocr


def main():
	parser = argparse.ArgumentParser(
		description="OCR an image and score it with a server's keyword dictionary.",
	)
	parser.add_argument("image", type=Path, help="Path to the image file")
	parser.add_argument("server_id", type=int, help="Discord server ID whose keywords are used")
	args = parser.parse_args()

	config = db.get_ocr_settings(args.server_id)
	if not config:
		parser.error(f"Server {args.server_id} does not exist in attachmentbot.sqlite3")

	image_bytes = args.image.read_bytes()
	text = run_ocr(image_bytes)
	points, hits = score(text, config["keywords"])

	print("OCR text:")
	print(text, end="" if text.endswith("\n") else "\n")
	print(f"\nPoints: {points}")
	print(f"Threshold: {config['detection_threshold']}")
	print(f"Would trigger: {points >= config['detection_threshold']}")
	if hits:
		print("Matched keywords:")
		for keyword, value in sorted(hits.items(), key=lambda item: (-item[1], item[0])):
			print(f"  {keyword}: {value}")
	else:
		print("Matched keywords: none")
	db.conn.close()


if __name__ == "__main__":
	main()
