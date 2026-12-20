"""SQLite tables shared by the Studio workspace and trainer."""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import declarative_base, relationship


def utc_now():
    """Keep timestamps in UTC without timezone offsets in SQLite."""
    return datetime.now(UTC).replace(tzinfo=None)


Base = declarative_base()


class Project(Base):
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, default="")
    project_type = Column(String(50), default="studio")
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    # Relationships
    datasets = relationship(
        "Dataset", back_populates="project", cascade="all, delete-orphan"
    )
    models = relationship(
        "Model", back_populates="project", cascade="all, delete-orphan"
    )
    classes = relationship(
        "ProjectClass", back_populates="project", cascade="all, delete-orphan"
    )


class ProjectClass(Base):
    __tablename__ = "project_classes"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    name = Column(String(255), nullable=False)
    color = Column(String(7), default="#FF0000")  # Hex color

    project = relationship("Project", back_populates="classes")


class Dataset(Base):
    __tablename__ = "datasets"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    name = Column(String(255), nullable=False)
    split = Column(String(20), default="train")  # train, valid, test
    created_at = Column(DateTime, default=utc_now)

    # Relationships
    project = relationship("Project", back_populates="datasets")
    images = relationship(
        "Image", back_populates="dataset", cascade="all, delete-orphan"
    )


class Image(Base):
    __tablename__ = "images"

    id = Column(Integer, primary_key=True, index=True)
    dataset_id = Column(Integer, ForeignKey("datasets.id"), nullable=False)
    filename = Column(String(255), nullable=False)
    filepath = Column(String(512), nullable=False)
    width = Column(Integer, default=0)
    height = Column(Integer, default=0)
    is_annotated = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utc_now)

    # Relationships
    dataset = relationship("Dataset", back_populates="images")
    annotations = relationship(
        "Annotation", back_populates="image", cascade="all, delete-orphan"
    )


class Annotation(Base):
    __tablename__ = "annotations"

    id = Column(Integer, primary_key=True, index=True)
    image_id = Column(Integer, ForeignKey("images.id"), nullable=False)
    class_id = Column(Integer, ForeignKey("project_classes.id"), nullable=False)
    annotation_type = Column(String(50), default="bbox")  # bbox, polygon, segmentation
    data = Column(JSON, nullable=False)  # Stores coordinates based on type
    created_at = Column(DateTime, default=utc_now)

    # Relationships
    image = relationship("Image", back_populates="annotations")
    project_class = relationship("ProjectClass")


class Model(Base):
    __tablename__ = "models"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    name = Column(String(255), nullable=False)
    architecture = Column(String(100), default="Tiny CNN")
    weights_path = Column(String(512), nullable=True)
    metrics = Column(JSON, default=dict)  # mAP, precision, recall, etc.
    status = Column(
        String(50), default="created"
    )  # created, training, completed, failed
    epochs = Column(Integer, default=10)
    batch_size = Column(Integer, default=1)
    created_at = Column(DateTime, default=utc_now)
    completed_at = Column(DateTime, nullable=True)

    # Relationships
    project = relationship("Project", back_populates="models")
    training_logs = relationship(
        "TrainingLog", back_populates="model", cascade="all, delete-orphan"
    )


class TrainingLog(Base):
    __tablename__ = "training_logs"

    id = Column(Integer, primary_key=True, index=True)
    model_id = Column(Integer, ForeignKey("models.id"), nullable=False)
    epoch = Column(Integer, nullable=False)
    train_loss = Column(Float, nullable=True)
    val_loss = Column(Float, nullable=True)
    metrics = Column(JSON, default=dict)
    created_at = Column(DateTime, default=utc_now)

    # Relationships
    model = relationship("Model", back_populates="training_logs")
