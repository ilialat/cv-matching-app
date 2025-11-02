import io
import hashlib
import logging
from typing import List, Tuple, BinaryIO
from PIL import Image
import pypdf
from docx import Document
import os

logger = logging.getLogger(__name__)


class FileCombiner:
    """Utility class for combining multiple files into a single PDF."""
    
    SUPPORTED_IMAGE_FORMATS = {'.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.gif'}
    SUPPORTED_PDF_FORMATS = {'.pdf'}
    SUPPORTED_DOC_FORMATS = {'.docx', '.doc'}
    
    @staticmethod
    def get_file_extension(filename: str) -> str:
        """Get lowercase file extension."""
        return os.path.splitext(filename.lower())[1]
    
    @staticmethod
    def is_supported_format(filename: str) -> bool:
        """Check if file format is supported for combination."""
        ext = FileCombiner.get_file_extension(filename)
        return ext in (
            FileCombiner.SUPPORTED_IMAGE_FORMATS | 
            FileCombiner.SUPPORTED_PDF_FORMATS | 
            FileCombiner.SUPPORTED_DOC_FORMATS
        )
    
    @staticmethod
    def combine_files(file_data_list: List[Tuple[str, bytes]]) -> Tuple[bytes, str]:
        """
        Combine multiple files into a single PDF.
        
        Args:
            file_data_list: List of tuples (filename, file_bytes)
            
        Returns:
            Tuple of (combined_pdf_bytes, combined_checksum)
            
        Raises:
            ValueError: If files cannot be processed or combined
        """
        if not file_data_list:
            raise ValueError("No files provided for combination")
        
        if len(file_data_list) == 1:
            filename, file_bytes = file_data_list[0]
            ext = FileCombiner.get_file_extension(filename)
            
            if ext in FileCombiner.SUPPORTED_PDF_FORMATS:
                checksum = hashlib.sha256(file_bytes).hexdigest()
                return file_bytes, checksum
            else:
                return FileCombiner._convert_single_file_to_pdf(filename, file_bytes)
        
        return FileCombiner._combine_multiple_files_to_pdf(file_data_list)
    
    @staticmethod
    def _convert_single_file_to_pdf(filename: str, file_bytes: bytes) -> Tuple[bytes, str]:
        """Convert a single file to PDF format."""
        ext = FileCombiner.get_file_extension(filename)
        
        try:
            if ext in FileCombiner.SUPPORTED_IMAGE_FORMATS:
                return FileCombiner._image_to_pdf(file_bytes)
            elif ext in FileCombiner.SUPPORTED_DOC_FORMATS:
                return FileCombiner._docx_to_pdf(file_bytes)
            else:
                raise ValueError(f"Unsupported file format: {ext}")
        except Exception as e:
            logger.error(f"Failed to convert {filename} to PDF: {e}")
            raise ValueError(f"Failed to convert {filename}: {str(e)}")
    
    @staticmethod
    def _combine_multiple_files_to_pdf(file_data_list: List[Tuple[str, bytes]]) -> Tuple[bytes, str]:
        """Combine multiple files into a single PDF."""
        pdf_writer = pypdf.PdfWriter()
        combined_data = b""
        
        try:
            for filename, file_bytes in file_data_list:
                logger.info(f"Processing file for combination: {filename}")
                ext = FileCombiner.get_file_extension(filename)
                
                if ext in FileCombiner.SUPPORTED_PDF_FORMATS:
                    pdf_reader = pypdf.PdfReader(io.BytesIO(file_bytes))
                    for page in pdf_reader.pages:
                        pdf_writer.add_page(page)
                elif ext in FileCombiner.SUPPORTED_IMAGE_FORMATS:
                    image_pdf_bytes, _ = FileCombiner._image_to_pdf(file_bytes)
                    pdf_reader = pypdf.PdfReader(io.BytesIO(image_pdf_bytes))
                    for page in pdf_reader.pages:
                        pdf_writer.add_page(page)
                elif ext in FileCombiner.SUPPORTED_DOC_FORMATS:
                    docx_pdf_bytes, _ = FileCombiner._docx_to_pdf(file_bytes)
                    pdf_reader = pypdf.PdfReader(io.BytesIO(docx_pdf_bytes))
                    for page in pdf_reader.pages:
                        pdf_writer.add_page(page)
                else:
                    raise ValueError(f"Unsupported file format: {ext} in {filename}")
                
                combined_data += file_bytes
            
            # Write combined PDF to bytes
            output_buffer = io.BytesIO()
            pdf_writer.write(output_buffer)
            combined_pdf_bytes = output_buffer.getvalue()
            
            # Generate checksum from combined content
            checksum = hashlib.sha256(combined_data).hexdigest()
            
            logger.info(f"Successfully combined {len(file_data_list)} files into PDF")
            return combined_pdf_bytes, checksum
            
        except Exception as e:
            logger.error(f"Failed to combine files: {e}")
            raise ValueError(f"Failed to combine files: {str(e)}")
    
    @staticmethod
    def _image_to_pdf(image_bytes: bytes) -> Tuple[bytes, str]:
        """Convert image bytes to PDF bytes."""
        try:
            image = Image.open(io.BytesIO(image_bytes))
            
            if image.mode != 'RGB':
                image = image.convert('RGB')
            
            output_buffer = io.BytesIO()
            image.save(output_buffer, format='PDF')
            pdf_bytes = output_buffer.getvalue()
            
            checksum = hashlib.sha256(image_bytes).hexdigest()
            
            return pdf_bytes, checksum
            
        except Exception as e:
            logger.error(f"Failed to convert image to PDF: {e}")
            raise ValueError(f"Failed to convert image to PDF: {str(e)}")
    
    @staticmethod
    def _docx_to_pdf(docx_bytes: bytes) -> Tuple[bytes, str]:
        """Convert DOCX bytes to PDF bytes."""
        try:
            doc = Document(io.BytesIO(docx_bytes))
            text_content = []
            
            for paragraph in doc.paragraphs:
                if paragraph.text.strip():
                    text_content.append(paragraph.text)
            
            from reportlab.pdfgen import canvas
            from reportlab.lib.pagesizes import letter
            
            output_buffer = io.BytesIO()
            c = canvas.Canvas(output_buffer, pagesize=letter)
            
            y_position = 750
            for line in text_content:
                if y_position < 50:  
                    c.showPage()
                    y_position = 750
                
                if len(line) > 80:
                    words = line.split()
                    current_line = ""
                    for word in words:
                        if len(current_line + word) < 80:
                            current_line += word + " "
                        else:
                            if current_line:
                                c.drawString(50, y_position, current_line.strip())
                                y_position -= 20
                            current_line = word + " "
                    if current_line:
                        c.drawString(50, y_position, current_line.strip())
                        y_position -= 20
                else:
                    c.drawString(50, y_position, line)
                    y_position -= 20
            
            c.save()
            pdf_bytes = output_buffer.getvalue()
            
            # Generate checksum
            checksum = hashlib.sha256(docx_bytes).hexdigest()
            
            return pdf_bytes, checksum
            
        except Exception as e:
            logger.error(f"Failed to convert DOCX to PDF: {e}")
            raise ValueError(f"Failed to convert DOCX to PDF: {str(e)}")
